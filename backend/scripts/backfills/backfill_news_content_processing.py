"""一次性补全脚本：给空摘要/空实体的 news_articles 重新过内容处理模型。

并发多批处理 + 有界多轮重试（失败记录下一轮再试）。游标(id 递增)选取，成功即回填
summary/entities/ai_insight。每批用独立会话，保证并发安全。进度每 200 条打一次。
"""

import asyncio
import os

os.environ['APP_ENV'] = 'dockerpg'

from config.database import AsyncSessionLocal  # noqa: E402
from sqlalchemy import or_, select  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402

from app.intelligence.models.content import PipelineArticle  # noqa: E402
from app.intelligence.services.collection_translation import CollectionTranslationService  # noqa: E402
from app.intelligence.services.content_processing import ContentProcessingService  # noqa: E402

BATCH = 10            # 每次 LLM 调用处理的记录数
CONCURRENCY = 8       # 并发批数
MAX_ROUNDS = 3        # 失败记录重试轮数
POLL = BATCH * CONCURRENCY  # 每轮拉取的记录数


async def process_batch(row_ids, snapshot, sem):
    """并发处理一批 id，各自独立会话。返回 (filled, failed)。"""
    async with sem:
        async with AsyncSessionLocal() as db:
            sessions = async_sessionmaker(bind=db.bind, expire_on_commit=False, autoflush=False)
            rows = (
                (await db.execute(select(PipelineArticle).where(PipelineArticle.id.in_(row_ids))))
                .scalars()
                .all()
            )
            records = [{'title': r.title, 'content': r.content, 'content_zh': r.content_zh} for r in rows]
            out_records, classifications = await ContentProcessingService.prepare(sessions, snapshot, records)
            filled = failed = 0
            for row, rec, (_cid, is_failed) in zip(rows, out_records, classifications):
                if is_failed:
                    failed += 1
                    continue
                row.summary = rec.get('summary') or ''
                row.entities = rec.get('entities') or []
                if rec.get('ai_insight') is not None:
                    row.ai_insight = rec['ai_insight']
                filled += 1
            await db.commit()
            return filled, failed


async def main() -> None:
    async with AsyncSessionLocal() as db:
        snapshot = await ContentProcessingService.freeze(db, {'type': 'news'})
        snapshot = await CollectionTranslationService.freeze(db, snapshot)
        sem = asyncio.Semaphore(CONCURRENCY)
        total_filled = total_failed = 0
        for round_no in range(1, MAX_ROUNDS + 1):
            round_filled = round_failed = round_processed = 0
            last_id = 0
            while True:
                row_ids = (
                    await db.execute(
                        select(PipelineArticle.id)
                        .where(
                            PipelineArticle.id > last_id,
                            or_(PipelineArticle.summary.is_(None), PipelineArticle.summary == ''),
                        )
                        .order_by(PipelineArticle.id)
                        .limit(POLL)
                    )
                ).scalars().all()
                if not row_ids:
                    break
                last_id = row_ids[-1]
                batches = [row_ids[i : i + BATCH] for i in range(0, len(row_ids), BATCH)]
                results = await asyncio.gather(*(process_batch(b, snapshot, sem) for b in batches), return_exceptions=True)
                for res in results:
                    if isinstance(res, BaseException):
                        round_failed += BATCH
                        continue
                    filled, failed = res
                    round_filled += filled
                    round_failed += failed
                    round_processed += filled + failed
                if round_processed % 1000 < POLL and round_processed:
                    print(f'round {round_no} processed={round_processed} filled={round_filled} failed={round_failed}', flush=True)
            total_filled += round_filled
            total_failed += round_failed
            print(f'ROUND {round_no} DONE filled={round_filled} failed={round_failed}', flush=True)
            if round_failed == 0:
                break
        print(f'ALL DONE filled={total_filled} failed={total_failed}', flush=True)


if __name__ == '__main__':
    asyncio.run(main())
