"""常驻 Kafka 内容消费端：统一 envelope → 处理（翻译/分类）→ 入库有效数据。

本进程订阅 `news_pipeline`（`KafkaSettings` 缺省 broker 为 `172.16.4.182:9092`）。
优先解析统一 envelope `KafkaContentMessage`（见 `app.intelligence.schemas.kafka_message`）；
对象不符合 envelope 时，再兼容扁平 JSON
``{title,url,author,ctime,content,content_md,site_name,domain}``
（映射进统一 envelope 再走同一条处理链路，只覆盖新闻和公众号）。该形状与
news-pipelines 的 `NewsArticlesPipeline.map_message` 读取格式一致。news-pipelines
当前代码没有把抓取结果发到这个主题的生产者。本进程使用独立消费组
（缺省 `pipesight_news_consumer`），不与其他消费端争抢分区：

- 解析并校验统一 envelope，非法消息跳过（提交 offset，不阻塞分区）；
- 按 content_type 幂等创建/复用 data_sources 来源（wechat 按 config.bizid）；
- 处理：按全局翻译模型补充译文；内容处理模型一次完成过滤、分类、摘要与实体抽取；
- 只写「有效数据」——标题/URL/DOI/去重校验失败的一律不入库；
- 手动按消息提交 offset：写入失败不提交（重试），Kafka 断连自动重连。

运行（与其它脚本一致，需指定目标环境）：

    APP_ENV=prod pipesight-kafka-consumer                  # 常驻消费（缺省从最新开始）
    pipesight-kafka-consumer --from-earliest --limit 50    # 回溯历史并只处理前 50 条
    pipesight-kafka-consumer --dry-run --limit 10          # 只打印映射、不写库

目标数据库守卫：仅允许 172.16.4.183/pipesight。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import signal
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

from aiokafka import AIOKafkaConsumer, TopicPartition
from aiokafka.structs import OffsetAndMetadata
from pydantic import ValidationError
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.business_ids import wire_id
from app.infrastructure.models.registry import register_sqlalchemy_models
from app.infrastructure.services.logging_support import logger
from app.intelligence.schemas.kafka_message import KafkaContentMessage
from app.intelligence.services.collection_persistence import CollectionPersistenceService
from app.intelligence.services.collection_translation import (
    CollectionTranslationService,
    TranslationConfigurationError,
    TranslationFailure,
)
from config.database import AsyncSessionLocal
from config.env import DataBaseConfig, KafkaConfig
from config.get_db import close_async_engine, init_create_table

ADAPTER_KEY = 'kafka_content_import'
CONTENT_TYPE_TO_SOURCE_TYPE = {'news': 'website', 'wechat': 'wechat', 'paper': 'paper'}
# 域名 → 中文来源名（与 news-pipelines 爬虫清单一致，见 backend/data/sources/site_names.json）。
_SITE_NAMES_PATH = Path(__file__).resolve().parents[4] / 'data/sources/site_names.json'


def _load_site_names() -> dict[str, str]:
    try:
        payload = json.loads(_SITE_NAMES_PATH.read_text(encoding='utf-8'))
        return {str(k).lower(): v for k, v in (payload.get('names') or {}).items()}
    except (OSError, ValueError):
        return {}


_SITE_NAMES = _load_site_names()


def _canonical_source_name(message: KafkaContentMessage) -> str | None:
    """按爬虫清单把来源地址映射为中文名；未收录返回 None（沿用原值）。"""
    for candidate in (message.source_url, message.source_name):
        value = (candidate or '').strip()
        if not value:
            continue
        host = urlsplit(value).netloc.lower() if '://' in value else value.lower()
        if not host:
            continue
        name = _SITE_NAMES.get(host) or _SITE_NAMES.get(host[4:] if host.startswith('www.') else host)
        if name:
            return name
    return None
TARGET_HOST = '172.16.4.183'
TARGET_DATABASE = 'pipesight'
STATS_LOG_INTERVAL_SECONDS = 30
# 每批处理的文章数：受 MAX_INPUT_CHARS=20000/篇 与内容处理模型 context_chars=100000 约束，
# 3 篇约 60K 字符，安全且摊销每次调用的固定开销。
PROCESS_BATCH_SIZE = 3
# 并发处理的 chunk 数：内容处理/翻译是网络 I/O 密集，并发可显著提升吞吐，
# 避免串行等待单个 LLM 调用把整体吞吐钉死在「3 篇 / 一次调用时延」上。
# 并发 24：预查重后约九成消息在 DB 层即跳过，只有少数 chunk 会调用 LLM，
# 适当提高并发可覆盖更多需要 LLM 的 chunk。
CONCURRENT_CHUNKS = 24
# 每次 getmany 拉取的上限：一轮里只有约 10% 是真正需要 LLM 的新文章，
# 拉大单轮批量可让大量查重命中的消息随少数 LLM chunk 一同快速推进，显著提升积压消化速度。
PROCESS_POLL_BATCH = 240
# 处理失败（摘要/实体校验不合格、模型调用失败等）的最大重试次数：模型输出有随机性，
# 重试往往能拿到合格结果；超过该次数仍不合格则丢弃该条（提交 offset），避免卡死分区。
MAX_PROCESS_RETRIES = 3


def _guard_target() -> None:
    """仅允许写生产 183/pipesight，其它目标直接拒绝。"""
    if (DataBaseConfig.db_host, DataBaseConfig.db_database) != (TARGET_HOST, TARGET_DATABASE):
        raise RuntimeError(
            f'仅允许 {TARGET_HOST}/{TARGET_DATABASE}，拒绝目标: {DataBaseConfig.db_host}/{DataBaseConfig.db_database}'
        )


def _unix_seconds_to_iso(value: Any) -> str | None:
    """把爬虫侧 unix 秒时间戳转成带时区的 ISO-8601 字符串；非法返回 None。"""
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if seconds <= 0:
        return None
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


_MD_LINK_RE = re.compile(r'!\[[^\]]*\]\([^)]*\)|\[([^\]]*)\]\([^)]*\)')


def _markdown_to_plain_text(value: str) -> str:
    """把爬虫 markdown 正文转成纯文本，保留空行作为段落分隔。"""
    text = value.replace('\r\n', '\n').replace('\r', '\n')
    text = _MD_LINK_RE.sub(lambda match: match.group(1) or '', text)  # 图片去掉，链接留文字
    text = re.sub(r'(?m)^\s{0,3}#{1,6}\s*', '', text)  # 标题标记
    text = re.sub(r'(?m)^\s{0,3}>\s?', '', text)  # 引用标记
    text = re.sub(r'(?m)^\s*(?:[-*+]\s+|\d+[.)]\s+)', '', text)  # 列表标记
    text = re.sub(r'[ \t]+', ' ', text)  # 折叠行内空白，保留换行
    text = re.sub(r' *\n *', '\n', text)
    text = re.sub(r'(\*\*|__|~~|`)', '', text)  # 行内强调/代码标记
    text = re.sub(r'\n{2,}', '\n\n', text)
    return text.strip()


def _prefer_content(data: dict) -> str | None:
    """优先取保留段落边界的正文：content_md 换行更多时用 markdown 转纯文本。"""
    content = data.get('content')
    content_md = data.get('content_md')
    if (
        isinstance(content_md, str)
        and content_md.strip()
        and (not isinstance(content, str) or content_md.count('\n') > content.count('\n'))
    ):
        return _markdown_to_plain_text(content_md)
    return content if isinstance(content, str) and content.strip() else None


def _normalize_crawler_message(data: dict) -> KafkaContentMessage | None:
    """把扁平爬虫 JSON 映射进统一 envelope；缺标题/URL 返回 None。

    news-pipelines 的 `NewsArticlesPipeline.map_message` 读取的是
    ``{title,url,author,ctime(unix秒),content,content_md,site_name,domain}``，
    ``domain == 'mp.weixin.qq.com'`` 视为公众号，其余视为新闻。
    """
    title = data.get('title')
    url = data.get('url')
    if not isinstance(title, str) or not title.strip() or not isinstance(url, str) or not url.strip():
        return None
    domain = data.get('domain') if isinstance(data.get('domain'), str) else ''
    site_name = data.get('site_name') if isinstance(data.get('site_name'), str) else ''
    content = _prefer_content(data)
    return KafkaContentMessage(
        schema_version=1,
        content_type='wechat' if domain == 'mp.weixin.qq.com' else 'news',
        source_name=site_name or domain or '未知来源',
        source_url=f'https://{domain}' if domain else None,
        source_bizid=None,
        item_id=None,
        title=title.strip(),
        url=url.strip(),
        author=data.get('author') if isinstance(data.get('author'), str) else None,
        published_at=_unix_seconds_to_iso(data.get('ctime')),
        content=content if isinstance(content, str) else None,
    )


def _parse_message(raw: Any) -> KafkaContentMessage | None:
    """把 Kafka 消息解析为统一 envelope；无法解析或不符合契约返回 None。"""
    if raw is None:
        return None
    try:
        data = json.loads(raw.decode('utf-8')) if isinstance(raw, (bytes, bytearray)) else raw
    except (json.JSONDecodeError, UnicodeDecodeError, TypeError) as exc:
        logger.warning('忽略无法解析的 Kafka 消息：%s', exc)
        return None
    if not isinstance(data, dict):
        logger.warning('忽略非 JSON 对象的 Kafka 消息：%s', type(data).__name__)
        return None
    try:
        return KafkaContentMessage.model_validate(data)
    except ValidationError:
        # 兼容 news-pipelines 爬虫侧历史格式（映射进统一 envelope）。
        message = _normalize_crawler_message(data)
        if message is None:
            logger.warning('忽略不符合统一 envelope 的消息：%s', sorted(data))
        return message


def _to_record(message: KafkaContentMessage) -> dict:
    """把统一 envelope 映射为 news_articles / papers 的候选记录。"""
    if message.content_type == 'paper':
        return {
            'title': message.title,
            'url': message.url,
            'doi': message.doi,
            'title_zh': message.title_zh,
            'authors': message.authors,
            'journal': message.journal,
            'published_date': message.published_date,
            'abstract': message.abstract or message.content,
            'abstract_zh': message.abstract_zh,
        }
    return {
        'title': message.title,
        'url': message.url,
        'author': message.author,
        'published_at': message.published_at,
        'content': message.content,
        'content_zh': message.content_zh,
    }


_source_lock = asyncio.Lock()


async def _ensure_source(db, message: KafkaContentMessage, now) -> Any:
    """幂等返回消息对应的 data_sources 行；首次出现时创建。

    并发 chunk 可能同时为首见来源建档：用进程内锁串行化「查重 + 建档」，
    建档后立即提交，避免多个 chunk 各自 INSERT 出同名重复来源。
    """
    from app.intelligence.models.collection import PipelineSource  # noqa: PLC0415

    async with _source_lock:
        source_type = CONTENT_TYPE_TO_SOURCE_TYPE[message.content_type]
        source_name = (_canonical_source_name(message) or message.source_name or '未知来源').strip()[:255]
        conditions = []
        if message.content_type == 'wechat' and message.source_bizid:
            conditions.append(PipelineSource.config['bizid'].astext == message.source_bizid)
        conditions.append(
            and_(
                func.lower(func.trim(PipelineSource.name)) == source_name.lower(),
                PipelineSource.type == source_type,
            )
        )
        row = None
        # 先匹配有效来源（不限定 adapter，避免 Kafka 公众号/网站与既有 RSS/网页来源重复建档）。
        for condition in conditions:
            row = (
                (await db.execute(select(PipelineSource).where(PipelineSource.deleted_at.is_(None), condition)))
                .scalars()
                .first()
            )
            if row is not None:
                break
        # 有效来源不存在时，若同名来源已被删除，仍返回该停用记录以跳过，避免自动重建。
        if row is None:
            for condition in conditions:
                row = (
                    (await db.execute(select(PipelineSource).where(PipelineSource.deleted_at.is_not(None), condition)))
                    .scalars()
                    .first()
                )
                if row is not None:
                    break
        if row is not None:
            return row
        config: dict = {}
        if message.source_bizid:
            config = {'bizid': message.source_bizid, 'account': message.source_name}
        source = PipelineSource(
            name=source_name,
            type=source_type,
            url=message.source_url,
            adapter=ADAPTER_KEY,
            cron=None,
            timezone='Asia/Shanghai',
            next_run_at=None,
            config=config,
            model_id=None,
            is_enabled=True,
            created_at=now,
            updated_at=now,
        )
        db.add(source)
        await db.commit()
        return source


async def _filter_existing_records(db, groups: dict[str, dict], outcome_by_msg: dict[int, str]) -> None:
    """调 LLM 前先按 URL/DOI 查库：已入库且已有摘要的文章直接跳过，不浪费模型调用。"""
    from sqlalchemy import or_, select  # noqa: PLC0415

    from app.intelligence.models.content import PipelineArticle, PipelinePaper  # noqa: PLC0415
    from app.intelligence.services.collection_persistence import canonical_url, normalize_doi  # noqa: PLC0415

    for kind, group in groups.items():
        records = group['records']
        if not records:
            continue
        news_urls: list[str] = []
        paper_dois: list[str] = []
        paper_urls: list[str] = []
        for record in records:
            try:
                url = canonical_url(record.get('url')) if record.get('url') else None
            except ValueError:
                url = None
            if kind == 'paper':
                try:
                    doi = normalize_doi(record.get('doi'))
                except ValueError:
                    doi = None
                if doi:
                    paper_dois.append(doi)
                if url:
                    paper_urls.append(url)
            elif url:
                news_urls.append(url)
        existing: set[str] = set()
        if kind == 'paper':
            filters = []
            if paper_dois:
                filters.append(PipelinePaper.doi.in_(paper_dois))
            if paper_urls:
                filters.append(PipelinePaper.url.in_(paper_urls))
            if filters:
                rows = (
                    await db.execute(
                        select(PipelinePaper.doi, PipelinePaper.url).where(
                            or_(*filters), PipelinePaper.summary.isnot(None), PipelinePaper.summary != ''
                        )
                    )
                ).all()
                for doi, url in rows:
                    if doi:
                        existing.add(f'doi:{doi}')
                    if url:
                        existing.add(f'url:{url}')
        elif news_urls:
            rows = (
                await db.execute(
                    select(PipelineArticle.url).where(
                        PipelineArticle.url.in_(news_urls),
                        PipelineArticle.summary.isnot(None),
                        PipelineArticle.summary != '',
                    )
                )
            ).all()
            existing.update(url for (url,) in rows)

        if not existing:
            continue
        kept = {'sources': [], 'records': [], 'msgs': []}
        for source, record, msg in zip(group['sources'], records, group['msgs']):
            hit = False
            try:
                url = canonical_url(record.get('url')) if record.get('url') else None
            except ValueError:
                url = None
            if kind == 'paper':
                try:
                    doi = normalize_doi(record.get('doi'))
                except ValueError:
                    doi = None
                hit = (doi is not None and f'doi:{doi}' in existing) or (url is not None and f'url:{url}' in existing)
            else:
                hit = url is not None and url in existing
            if hit:
                outcome_by_msg[id(msg)] = 'skipped'
            else:
                kept['sources'].append(source)
                kept['records'].append(record)
                kept['msgs'].append(msg)
        group.clear()
        group.update(kept)


async def _process_batch(messages: list, args) -> list[tuple[Any, str]]:
    """批量处理消息：同类型合并为一次翻译 + 一次打标签调用，再逐条写库。"""
    from app.intelligence.services.content_processing import ContentProcessingService  # noqa: PLC0415

    now = datetime.now(timezone.utc)
    outcome_by_msg: dict[int, str] = {}

    async with AsyncSessionLocal() as db:
        groups: dict[str, dict] = {}
        for msg in messages:
            message = _parse_message(msg.value)
            if message is None:
                outcome_by_msg[id(msg)] = 'skipped'
                continue
            if args.dry_run:
                _preview(message)
                outcome_by_msg[id(msg)] = 'skipped'
                continue
            source = await _ensure_source(db, message, now)
            if not source.is_enabled:
                # 来源在「是否启用」中被停用：数据不入系统，提交 offset 跳过。
                outcome_by_msg[id(msg)] = 'skipped'
                continue
            record = _to_record(message)
            kind = 'paper' if source.type == 'paper' else 'news'
            group = groups.setdefault(kind, {'sources': [], 'records': [], 'msgs': []})
            group['sources'].append(source)
            group['records'].append(record)
            group['msgs'].append(msg)

        # URL/DOI 预查重：已入库且已有摘要的记录直接跳过，不调用翻译/处理模型。
        await _filter_existing_records(db, groups, outcome_by_msg)

        sessions = async_sessionmaker(bind=db.bind, expire_on_commit=False, autoflush=False)
        for kind, group in groups.items():
            if not group['records']:
                continue
            try:
                first_source = group['sources'][0]
                snapshot = await ContentProcessingService.freeze(
                    db,
                    {'type': first_source.type, 'model_id': first_source.model_id, 'source': {'id': wire_id(first_source.id), 'name': first_source.name}},
                )
                try:
                    snapshot = await CollectionTranslationService.freeze(db, snapshot)
                    await db.commit()
                    group['records'] = await CollectionTranslationService.translate(sessions, snapshot, group['records'])
                except (TranslationConfigurationError, TranslationFailure) as exc:
                    logger.warning('翻译跳过（保留原文）：{}', exc)
                await db.commit()
                records, classifications = await ContentProcessingService.prepare(sessions, snapshot, group['records'])

                for source, record, msg, (category_id, failed) in zip(group['sources'], records, group['msgs'], classifications):
                    if failed:
                        # 处理失败（摘要/实体不合格、模型调用失败等）→ 交给消费端有界重试，重试耗尽才丢弃。
                        outcome_by_msg[id(msg)] = 'error'
                        continue
                    if record.get('_processing_excluded'):
                        outcome_by_msg[id(msg)] = 'skipped'
                        continue
                    try:
                        saved = await CollectionPersistenceService.save_record(db, source, record, now, category_id=category_id)
                        await db.commit()
                        outcome_by_msg[id(msg)] = 'inserted' if saved else 'skipped'
                    except (ValueError, TypeError, KeyError, IntegrityError) as exc:
                        await db.rollback()
                        logger.warning('拒绝无效内容（不入库）：%s', exc)
                        outcome_by_msg[id(msg)] = 'skipped'
                    except BaseException:
                        await db.rollback()
                        raise
            except Exception:
                logger.exception('批量处理失败（不提交 offset，稍后重试）')
                for msg in group['msgs']:
                    outcome_by_msg.setdefault(id(msg), 'error')

    return [(msg, outcome_by_msg.get(id(msg), 'skipped')) for msg in messages]


def _preview(message: KafkaContentMessage) -> None:
    print(
        json.dumps(
            {
                'content_type': message.content_type,
                'source_name': message.source_name,
                'title': message.title,
                'url': message.url,
                'doi': message.doi,
                'published_at': message.published_at,
            },
            ensure_ascii=False,
        ),
        flush=True,
    )


async def _handle_message(msg, args) -> str:
    message = _parse_message(msg.value)
    if message is None:
        return 'skipped'
    if args.dry_run:
        _preview(message)
        return 'skipped'
    results = await _process_batch([msg], args)
    return results[0][1]


async def _consume_once(stop_event: asyncio.Event, args) -> None:
    consumer = AIOKafkaConsumer(
        KafkaConfig.kafka_topic,
        bootstrap_servers=KafkaConfig.kafka_bootstrap_servers,
        group_id=KafkaConfig.kafka_group_id,
        auto_offset_reset='earliest' if args.from_earliest else 'latest',
        enable_auto_commit=False,
        max_poll_records=PROCESS_POLL_BATCH,
    )
    await consumer.start()
    stats = {'received': 0, 'inserted': 0, 'skipped': 0, 'errors': 0}
    last_log = monotonic()
    sem = asyncio.Semaphore(CONCURRENT_CHUNKS)
    # 每个 (partition, offset) 的处理失败重试计数：有界重试，耗尽后丢弃并提交 offset。
    retry_count: dict[tuple[int, int], int] = {}
    # 失败消息内存重试队列：不回退分区 offset，避免单条失败阻塞后续消息和提交。
    retry_queue: list[Any] = []
    try:
        while not stop_event.is_set():
            try:
                batch = await asyncio.wait_for(consumer.getmany(timeout_ms=1000), timeout=10)
            except asyncio.TimeoutError:
                continue
            # 收集本批所有 chunk（跨分区），并发处理以提升吞吐。
            chunks: list[list] = []
            for records in batch.values():
                if not records:
                    continue
                for start in range(0, len(records), PROCESS_BATCH_SIZE):
                    chunks.append(records[start : start + PROCESS_BATCH_SIZE])
            if not chunks:
                continue

            async def _run(chunk):
                async with sem:
                    return await _process_batch(chunk, args)

            gathered = await asyncio.gather(*(_run(c) for c in chunks), return_exceptions=True)

            # 汇总每个分区的 {offset: outcome}，失败消息进入内存重试队列（不回退 offset）。
            by_partition: dict[int, dict[int, str]] = {}
            next_retry: list[Any] = []
            for chunk, res in zip(chunks, gathered):
                if isinstance(res, BaseException):
                    for msg in chunk:
                        key = (msg.partition, msg.offset)
                        stats['errors'] += 1
                        by_partition.setdefault(msg.partition, {})[msg.offset] = 'error'
                        retry_count[key] = retry_count.get(key, 0) + 1
                        if retry_count[key] <= MAX_PROCESS_RETRIES:
                            next_retry.append(msg)
                        else:
                            retry_count.pop(key, None)
                    continue
                for msg, outcome in res:
                    key = (msg.partition, msg.offset)
                    stats['received'] += 1
                    if outcome == 'inserted':
                        stats['inserted'] += 1
                        retry_count.pop(key, None)
                    elif outcome == 'skipped':
                        stats['skipped'] += 1
                        retry_count.pop(key, None)
                    else:
                        stats['errors'] += 1
                        retry_count[key] = retry_count.get(key, 0) + 1
                        if retry_count[key] <= MAX_PROCESS_RETRIES:
                            next_retry.append(msg)
                        else:
                            retry_count.pop(key, None)
                    by_partition.setdefault(msg.partition, {})[msg.offset] = outcome

            # 本批所有 offset 均已有明确结果（失败消息已转入内存重试队列，耗尽则丢弃），
            # 直接提交到各分区本批最大 offset+1，不再因单条失败 seek 回退阻塞整个分区。
            commit_targets: dict[TopicPartition, int] = {}
            for partition, offmap in by_partition.items():
                if not offmap:
                    continue
                tp = TopicPartition(KafkaConfig.kafka_topic, partition)
                commit_targets[tp] = max(offmap) + 1

            if commit_targets and not args.dry_run:
                try:
                    await consumer.commit(
                        {tp: OffsetAndMetadata(off, '') for tp, off in commit_targets.items()}
                    )
                except Exception as exc:
                    logger.warning('提交 offset 失败：%s', exc)

            # 处理上一轮失败的消息（内存重试，小批量并发）；再次失败进入下一轮队列。
            pending_retry, retry_queue = retry_queue, []
            if pending_retry:
                retry_chunks = [
                    pending_retry[i : i + PROCESS_BATCH_SIZE] for i in range(0, len(pending_retry), PROCESS_BATCH_SIZE)
                ]
                retry_gathered = await asyncio.gather(*(_run(c) for c in retry_chunks), return_exceptions=True)
                for chunk, res in zip(retry_chunks, retry_gathered):
                    if isinstance(res, BaseException):
                        for msg in chunk:
                            key = (msg.partition, msg.offset)
                            stats['errors'] += 1
                            retry_count[key] = retry_count.get(key, 0) + 1
                            if retry_count[key] <= MAX_PROCESS_RETRIES:
                                retry_queue.append(msg)
                            else:
                                retry_count.pop(key, None)
                        continue
                    for msg, outcome in res:
                        key = (msg.partition, msg.offset)
                        stats['received'] += 1
                        if outcome == 'inserted':
                            stats['inserted'] += 1
                            retry_count.pop(key, None)
                        elif outcome == 'skipped':
                            stats['skipped'] += 1
                            retry_count.pop(key, None)
                        else:
                            stats['errors'] += 1
                            retry_count[key] = retry_count.get(key, 0) + 1
                            if retry_count[key] <= MAX_PROCESS_RETRIES:
                                retry_queue.append(msg)
                            else:
                                retry_count.pop(key, None)
            # 把本轮新失败的消息并入下一轮重试队列
            retry_queue.extend(next_retry)

            if args.limit and stats['received'] >= args.limit:
                stop_event.set()
            if monotonic() - last_log >= STATS_LOG_INTERVAL_SECONDS:
                logger.info(f'Kafka 消费统计：{stats}')
                last_log = monotonic()
    finally:
        try:
            await consumer.stop()
        except Exception:
            pass


async def _run(stop_event: asyncio.Event, args) -> None:
    while not stop_event.is_set():
        try:
            await _consume_once(stop_event, args)
        except Exception as exc:  # noqa: PERF203 —— Kafka 断连自动重连
            logger.exception('Kafka 消费异常，5 秒后重连')
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env', default='dev', help='运行环境（由 config.env 读取对应 .env 文件）')
    parser.add_argument('--from-earliest', action='store_true', help='从分区最早开始消费')
    parser.add_argument('--limit', type=int, default=0, help='最多处理条数（0 表示不限）')
    parser.add_argument('--dry-run', action='store_true', help='只打印映射结果、不写库')
    args = parser.parse_args()

    async def runner() -> None:
        if not args.dry_run:
            _guard_target()
            register_sqlalchemy_models()
            await init_create_table()
        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        try:
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, RuntimeError):
            # Windows 或非主线程事件循环不支持 Unix signal handler；取消任务仍可退出。
            pass
        try:
            await _run(stop_event, args)
        finally:
            if not args.dry_run:
                await close_async_engine()

    try:
        asyncio.run(runner())
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
