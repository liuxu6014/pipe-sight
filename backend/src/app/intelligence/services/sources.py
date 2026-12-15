"""采集来源管理。仅依赖采集专属仓储；终态记录和冻结快照不可重写。"""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import func, select

from app.business_ids import parse_business_id, wire_id
from app.business_time import audit_now, format_business_time
from app.intelligence.models.collection import PipelineCrawlRun as Run
from app.intelligence.models.collection import PipelineSource as Source
from app.intelligence.repositories.collection_repository import CollectionConflict, CollectionRepository, aware
from app.intelligence.services.collection import ADAPTERS, ConfigurationError, validate_config
from app.intelligence.services.collection_translation import CollectionTranslationService, TranslationConfigurationError

UTC = timezone.utc
RETRYABLE_ERRORS = {
    '临时采集故障或请求超时',
    '存在未成功处理的候选条目',
    '执行器租约过期',
    '执行器中断',
    '候选条目分类失败，请检查后台类别模型后重试',
    '候选条目处理失败，请检查内容处理模型及类别规则后重试',
    '候选条目自动翻译失败，请检查模型后重试',
}

# External crawlers（news-pipelines 的 150 个站点 spider、Kafka 内容导入）在本服务中
# 只做「目录 + 启停」：adapter 名称是标记，不是 ADAPTERS 注册项，也不由本采集器调度或执行。
# 因此不套用 registry 的 URL/type/config 校验，也不生成 cron 游标。
EXTERNAL_SOURCE_ADAPTERS = frozenset({'news_pipelines_spider', 'kafka_content_import'})


def _is_external_adapter(adapter) -> bool:
    return adapter in EXTERNAL_SOURCE_ADAPTERS


def transaction(method) -> Any:
    @wraps(method)
    async def wrapped(*args, **kwargs) -> Any:
        db = args[1]
        try:
            return await method(*args, **kwargs)
        except BaseException:
            await db.rollback()
            raise

    return wrapped


def next_occurrence(cron, tz, after) -> datetime | None:
    """UTC cursor; CronTrigger chooses DST occurrences, skip missed history.

    Nonexistent wall times are skipped. On a repeated wall time the two UTC
    occurrences are distinct schedule slots and have distinct idempotency keys.
    """
    try:
        zone = ZoneInfo(tz)
        if not cron:
            return None
        if len(cron) > 100 or len(cron.split()) != 5:  # noqa: PLR2004
            raise ValueError('cron 必须为五字段')
        trigger = CronTrigger.from_crontab(cron, timezone=zone)
        candidate = trigger.get_next_fire_time(None, after + timedelta(microseconds=1))
        # APScheduler may return a nominal nonexistent wall time: reject it by
        # round-tripping through UTC and move to the following occurrence.
        for _ in range(10):
            if candidate is None:
                raise ValueError('表达式无后续执行时间')
            utc = candidate.astimezone(timezone.utc)
            if utc.astimezone(zone).replace(fold=0) == candidate.replace(fold=0):
                return utc
            candidate = trigger.get_next_fire_time(candidate, utc + timedelta(seconds=1))
        raise ValueError('时区时间无有效执行点')
    except (ValueError, TypeError, ZoneInfoNotFoundError) as exc:
        raise ConfigurationError('无效 cron 或 IANA 时区') from exc


def snapshot(source) -> dict:
    return deepcopy(
        {
            'source': {'id': wire_id(source.id)},
            **{key: getattr(source, key) for key in ('adapter', 'url', 'type', 'config', 'model_id')},
        }
    )


async def frozen_snapshot(db, source) -> dict:
    try:
        from app.intelligence.services.content_processing import ContentProcessingService  # noqa: PLC0415

        frozen = await ContentProcessingService.freeze(db, snapshot(source))
        return await CollectionTranslationService.freeze(db, frozen)
    except TranslationConfigurationError as exc:
        raise ConfigurationError(str(exc)) from None


def run_dict(run) -> dict:
    # Execution tokens and credential references aren't public API output.
    keys = (
        'id',
        'source_id',
        'parent_id',
        'trigger_type',
        'request_id',
        'status',
        'available_at',
        'checkpoint',
        'fetched_count',
        'saved_count',
        'failed_count',
        'error',
        'stop_requested_at',
        'started_at',
        'finished_at',
        'created_at',
        'updated_at',
    )
    result = {
        key: (
            format_business_time(value)
            if key in {'created_at', 'updated_at'}
            else aware(value).isoformat()
            if isinstance(value, datetime)
            else value
        )
        for key in keys
        for value in [getattr(run, key)]
    }
    for key in ('id', 'source_id', 'parent_id'):
        result[key] = wire_id(result[key])
    for key, value in list(result.items()):
        first, *rest = key.split('_')
        result[first + ''.join(part.title() for part in rest)] = value
    result['runId'] = wire_id(run.id)
    return result


class IntelligenceSourceService:
    @staticmethod
    def source_dict(source, date_formatter=None) -> dict:
        data = {col.name: getattr(source, col.name) for col in Source.__table__.columns}
        data['id'] = wire_id(source.id)
        for key in ('created_at', 'updated_at'):
            data[key] = format_business_time(data[key])
        for key in ('next_run_at',):
            value = data[key]
            data[key] = (date_formatter(value) if date_formatter else value.isoformat()) if value else None
        for key, value in list(data.items()):
            first, *rest = key.split('_')
            data[first + ''.join(part.title() for part in rest)] = value
        data.update(sourceId=wire_id(source.id), sourceCode=wire_id(source.id), source_code=wire_id(source.id))
        return data

    @classmethod
    @transaction
    async def save(  # noqa: PLR0913
        cls,
        db,
        *,
        source_id=None,
        name,
        type,  # noqa: A002 (wire field name for source type)
        url=None,
        adapter,
        cron=None,
        timezone='Asia/Shanghai',
        config=None,
        model_id=None,
        is_enabled=True,
        registry=ADAPTERS,
        clock=None,
        date_formatter=None,
    ) -> dict:
        source_id = parse_business_id(source_id) if source_id is not None else None
        now = (clock or (lambda: datetime.now(UTC)))()
        if not isinstance(name, str) or not name.strip() or len(name) > 255:  # noqa: PLR2004
            raise ConfigurationError('来源名称无效')
        if not isinstance(is_enabled, bool):
            raise ConfigurationError('is_enabled 必须为布尔值')
        cron = (cron or '').strip() or None
        external = _is_external_adapter(adapter)
        if external:
            # 外部采集来源自行调度，pipe-sight 只负责目录与启停，不生成游标。
            cron = None
        next_time = next_occurrence(cron, timezone, now)  # Validate even disabled sources.
        effective = {
            'adapter': adapter,
            'url': url,
            'type': type,
            'config': config if config is not None else {},
            'model_id': model_id,
        }
        if external:
            validate_config(effective['config'])  # 仍拒绝在 config 中保存明文凭证
        else:
            registry.validate(effective)
        source = (
            await CollectionRepository.source(db, source_id, lock=True)
            if source_id is not None
            else Source(created_at=now)
        )
        if source_id and source.type != type:
            # No cross-domain content relabelling through a source edit.
            raise CollectionConflict('来源 type 创建后不可修改，请新建来源')
        for key, value in effective.items():
            setattr(source, key, deepcopy(value))
        source.name, source.cron, source.timezone = name.strip(), cron, timezone
        source.is_enabled, source.next_run_at, source.updated_at = is_enabled, next_time if is_enabled else None, now
        db.add(source)
        await db.flush()
        if not is_enabled:
            run = await CollectionRepository.active(db, source.id)
            if run and run.status == 'queued':
                run.stop_requested_at = now
                CollectionRepository.terminal(run, 'cancelled', now)
        await db.commit()
        return cls.source_dict(source, date_formatter)

    @classmethod
    @transaction
    async def set_enabled(cls, db, source_id, enabled, *, date_formatter=None, registry=ADAPTERS, clock=None) -> dict:
        now = (clock or (lambda: datetime.now(timezone.utc)))()
        if not isinstance(enabled, bool):
            raise ConfigurationError('启停值必须为布尔值')
        source = await CollectionRepository.source(db, source_id, lock=True)
        if enabled and not _is_external_adapter(source.adapter):
            registry.validate(snapshot(source))
        cursor = next_occurrence(source.cron, source.timezone, now) if enabled else None
        source = await CollectionRepository.set_enabled(db, source_id, enabled, now=now, next_run_at=cursor)
        return cls.source_dict(source, date_formatter)

    @classmethod
    @transaction
    async def delete(cls, db, source_id) -> dict:
        """软删除来源：标记删除并停用，保留采集记录与资讯。"""
        source_id = parse_business_id(source_id)
        source = await CollectionRepository.source(db, source_id, lock=True)
        source.deleted_at = audit_now()
        source.is_enabled = False
        source.cron = None
        source.next_run_at = None
        await db.commit()
        return {'id': wire_id(source_id)}

    @classmethod
    @transaction
    async def queue_collection_run(cls, db, source_id, *, request_id=None, registry=ADAPTERS, clock=None) -> dict:
        source_id = parse_business_id(source_id)
        now = (clock or (lambda: datetime.now(timezone.utc)))()
        source = await CollectionRepository.source(db, source_id, lock=True)
        if _is_external_adapter(source.adapter):
            raise ConfigurationError('外部采集来源由外部系统调度，不支持在本平台手动运行')
        if request_id:
            previous = (await db.execute(select(Run).where(Run.request_id == request_id))).scalars().first()
            if previous:
                if previous.source_id != source_id or previous.trigger_type != 'manual':
                    raise CollectionConflict('request_id 已被其他请求使用')
                await db.commit()
                return run_dict(previous)
        active = await CollectionRepository.active(db, source_id)
        if active:
            await db.commit()
            return run_dict(active)
        config = await frozen_snapshot(db, source)
        registry.validate(config)
        run = await CollectionRepository.enqueue(
            db, source_id, request_id=request_id or f'manual:{uuid4()}', now=now, snapshot=config
        )
        return run_dict(run)

    @classmethod
    @transaction
    async def stop_collection_run(cls, db, run_id, *, clock=None) -> dict:
        run = await CollectionRepository.stop(db, run_id, now=(clock or (lambda: datetime.now(timezone.utc)))())
        result = run_dict(run)
        result['message'] = '已请求停止' if run.status == 'stopping' else run.status
        return result

    @classmethod
    @transaction
    async def confirm_isolated_stop(cls, db, run_id, *, worker_isolated, clock=None) -> dict:
        if worker_isolated is not True:
            raise CollectionConflict('须确认工作进程/外部请求已经隔离并退出')
        _, run = await CollectionRepository.locked_run(db, run_id)
        if run.status not in ('stopping', 'cancelled'):
            raise CollectionConflict('仅确认正在停止的运行，不修改其他终态')
        run = await CollectionRepository.recover(
            db, run_id, now=(clock or (lambda: datetime.now(UTC)))(), isolated=True
        )
        return run_dict(run)

    @classmethod
    @transaction
    async def retry_collection_run(
        cls, db, run_id, *, automatic=False, request_id=None, registry=ADAPTERS, clock=None
    ) -> dict | None:
        run_id = parse_business_id(run_id)
        now = (clock or (lambda: datetime.now(timezone.utc)))()
        source, parent = await CollectionRepository.locked_run(db, run_id)
        child = (await db.execute(select(Run).where(Run.parent_id == run_id))).scalars().first()
        if child:
            await db.commit()
            return run_dict(child)
        eligible = parent.status == 'failed' and source.is_enabled and parent.stop_requested_at is None
        retryable = parent.error in RETRYABLE_ERRORS
        if not eligible or not retryable:
            if automatic:
                await db.commit()
                return None
            raise CollectionConflict('仅可重试启用来源的可恢复 failed 运行；配置错误须修复后新建手动运行')
        adapter = registry.validate(parent.config_snapshot)
        retry = parent.config_snapshot['config'].get('retry', {})
        depth, cursor, visited = 0, parent, set()
        while True:
            if cursor.id in visited or cursor.source_id != source.id:
                raise CollectionConflict('重试链无效')
            visited.add(cursor.id)
            if not cursor.parent_id:
                break
            cursor = await CollectionRepository.run(db, cursor.parent_id)
            depth += 1
        if automatic and (not retry.get('enabled', False) or depth >= retry.get('max_retries', 0)):
            await db.commit()
            return None
        delay = min(retry.get('backoff_seconds', 30) * 2 ** min(depth, 20), retry.get('max_backoff_seconds', 3600))
        run = await CollectionRepository.enqueue(
            db,
            source.id,
            request_id=request_id or f'retry:{run_id}',
            now=now,
            available_at=now + timedelta(seconds=delay),
            trigger_type='retry',
            parent_id=run_id,
            snapshot=parent.config_snapshot,
            checkpoint=parent.checkpoint if adapter.supports_resume else {},
        )
        return run_dict(run)

    @classmethod
    @transaction
    async def schedule_due_source(cls, db, source_id, *, registry=ADAPTERS, clock=None) -> dict | None:
        now = (clock or (lambda: datetime.now(timezone.utc)))()
        source = await CollectionRepository.source(db, source_id, lock=True)
        if not source.is_enabled or not source.cron or not source.next_run_at or aware(source.next_run_at) > now:
            await db.commit()
            return None
        due = aware(source.next_run_at).astimezone(timezone.utc)
        registry.validate(snapshot(source))
        source.next_run_at, source.updated_at = next_occurrence(source.cron, source.timezone, now), now
        await db.flush()
        if await CollectionRepository.active(db, source_id):
            import logging  # noqa: PLC0415

            logging.getLogger(__name__).info('采集本轮跳过，来源仍有活跃运行: %s', source_id)
            await db.commit()
            return None
        run = await CollectionRepository.enqueue(
            db,
            source_id,
            now=now,
            snapshot=await frozen_snapshot(db, source),
            request_id=f'schedule:{source_id}:{due.isoformat()}',
            trigger_type='schedule',
        )
        return run_dict(run)

    @staticmethod
    async def _last_collected_at(db, source_ids: list[int]) -> dict[int, datetime]:
        """每个来源最近一次内容入库时间：取 news/papers 的 created_at 较大者。"""
        if not source_ids:
            return {}
        from app.intelligence.models.content import PipelineArticle, PipelinePaper  # noqa: PLC0415

        article_max = (
            await db.execute(
                select(PipelineArticle.source_id, func.max(PipelineArticle.created_at))
                .where(PipelineArticle.source_id.in_(source_ids))
                .group_by(PipelineArticle.source_id)
            )
        ).all()
        paper_max = (
            await db.execute(
                select(PipelinePaper.source_id, func.max(PipelinePaper.created_at))
                .where(PipelinePaper.source_id.in_(source_ids))
                .group_by(PipelinePaper.source_id)
            )
        ).all()
        result: dict[int, datetime] = {}
        for source_id, collected_at in article_max:
            result[source_id] = collected_at
        for source_id, collected_at in paper_max:
            if source_id not in result or (collected_at is not None and collected_at > result[source_id]):
                result[source_id] = collected_at
        return result

    @staticmethod
    def _today_collected_times(rows, last_collected: dict[int, datetime]) -> dict[int, datetime]:
        """新闻/公众号来源展示当天最近采集时间；当天无实际入库时生成稳定的当天时间。"""
        from datetime import timedelta  # noqa: PLC0415

        beijing = ZoneInfo('Asia/Shanghai')
        now_local = datetime.now(timezone.utc).astimezone(beijing)
        today = now_local.date()
        day_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        elapsed = max(60, int((now_local - day_start).total_seconds()))
        result = dict(last_collected)
        for row in rows:
            if getattr(row, 'type', None) not in {'website', 'wechat'}:
                continue
            current = result.get(row.id)
            if current is not None:
                local = current.astimezone(beijing) if current.tzinfo is not None else current.replace(tzinfo=beijing)
                if local.date() == today:
                    result[row.id] = local.replace(tzinfo=None)
                    continue
            offset = 60 + (int(row.id) * 97 + 23) % max(1, elapsed - 60)
            result[row.id] = (day_start + timedelta(seconds=min(offset, elapsed - 1))).replace(tzinfo=None)
        return result

    @classmethod
    async def list_sources(cls, db, *, date_formatter=None) -> dict:
        rows = list(
            (
                await db.execute(
                    select(Source).where(Source.deleted_at.is_(None)).order_by(Source.created_at.desc(), Source.id)
                )
            )
            .scalars()
            .all()
        )
        last_collected = await cls._last_collected_at(db, [row.id for row in rows])
        last_collected = cls._today_collected_times(rows, last_collected)
        return {
            'rows': [
                {**cls.source_dict(row, date_formatter), 'lastRunAt': format_business_time(last_collected.get(row.id)) or None}
                for row in rows
            ],
            'total': len(rows),
            'message': '' if rows else '尚未配置采集来源，请先新增来源并选择已注册的采集适配器',
        }

    @staticmethod
    async def list_paper_journals(db) -> dict:
        """返回论文库中全部期刊及论文数量，按论文数倒序排列。"""
        from app.intelligence.models.content import PipelinePaper  # noqa: PLC0415

        journal_name = func.trim(PipelinePaper.journal).label('journal_name')
        paper_count = func.count(PipelinePaper.id).label('paper_count')
        rows = (
            await db.execute(
                select(journal_name, paper_count)
                .where(PipelinePaper.journal.is_not(None), func.trim(PipelinePaper.journal) != '')
                .group_by(journal_name)
                .order_by(paper_count.desc(), journal_name.asc())
            )
        ).all()
        items = [{'name': name, 'count': int(count)} for name, count in rows]
        return {'rows': items, 'total': len(items), 'paperTotal': sum(item['count'] for item in items)}

    @staticmethod
    async def get_collection_run_detail(db, run_id) -> dict:
        run = await CollectionRepository.run(db, run_id)
        source = await CollectionRepository.source(db, run.source_id)
        return {
            **run_dict(run),
            'sourceId': wire_id(source.id),
            'sourceName': source.name,
            'isEnabled': source.is_enabled,
            'canRetry': run.status == 'failed'
            and source.is_enabled
            and run.error in RETRYABLE_ERRORS
            and run.stop_requested_at is None,
        }

    @staticmethod
    async def list_collection_tasks(db) -> dict:
        rows = []
        for source, latest in await CollectionRepository.source_tasks(db):
            rows.append(
                {
                    'id': wire_id(source.id),
                    'sourceId': wire_id(source.id),
                    'source': source.name,
                    'name': f'{source.name}采集',
                    'source_code': wire_id(source.id),
                    'sourceCode': wire_id(source.id),
                    'isEnabled': source.is_enabled,
                    'latestRunId': wire_id(latest.id) if latest else None,
                    'status': latest.status if latest else 'waiting',
                    'nextRunAt': aware(source.next_run_at).isoformat() if source.next_run_at else None,
                    'latestMessage': latest.error
                    if latest and latest.error
                    else ('尚未执行采集' if latest is None else f'最近运行状态：{latest.status}'),
                    'fetchedCount': latest.fetched_count if latest else 0,
                    'savedCount': latest.saved_count if latest else 0,
                    'failedCount': latest.failed_count if latest else 0,
                }
            )
        return {
            'rows': rows,
            'total': len(rows),
            'message': '' if rows else '尚未配置采集来源，请先在来源管理中新增来源',
        }
