"""用 DeepSeek 生成前端前 5 页论文（按发布日期倒序前 50 篇）的 partners/cooperation。

与列表页排序一致：published_date desc, id desc。只回填缺失/为空的字段，保留已有非空值。
"""

import asyncio
import os

os.environ['APP_ENV'] = 'dockerpg'

from sqlalchemy import select, text  # noqa: E402

from app.infrastructure.models.registry import register_sqlalchemy_models  # noqa: E402
from app.intelligence.models.content import PipelinePaper  # noqa: E402
from app.intelligence.services.entities import EntityExtractionService  # noqa: E402
from config.database import AsyncSessionLocal  # noqa: E402

PAGES = 5
PAGE_SIZE = 10
MODEL_ID = 3  # Qwen/Qwen3-235B-A22B-Instruct-2507
CONCURRENCY = 6


async def process_one(paper_id, sem):
    async with sem:
        try:
            async with AsyncSessionLocal() as db:
                paper = (
                    (await db.execute(select(PipelinePaper).where(PipelinePaper.id == paper_id)))
                    .scalars()
                    .first()
                )
                if paper is None:
                    return False
                title = (paper.title_zh or paper.title or '').strip()
                content = (paper.abstract_zh or paper.abstract or '').strip()
                if not title:
                    return False
                enrichment = await EntityExtractionService.enrich(
                    db, title=title, content=content, model_id=MODEL_ID, kind='paper', summary=paper.summary
                )
                if not enrichment or not enrichment.get('ai_insight'):
                    return False
                insight = enrichment['ai_insight']
                existing = paper.ai_insight if isinstance(paper.ai_insight, dict) else {}
                merged = {**existing, **{key: value for key, value in insight.items() if value is not None}}
                # 强制用 235B 结果覆盖 partners/cooperation，替换之前 DeepSeek 生成的内容。
                merged['partners'] = insight.get('partners')
                merged['cooperation'] = insight.get('cooperation')
                paper.ai_insight = merged or None
                await db.commit()
                return True
        except Exception:  # noqa: BLE001
            return False


async def main() -> None:
    register_sqlalchemy_models()
    limit = PAGES * PAGE_SIZE
    async with AsyncSessionLocal() as db:
        # 与论文列表页一致的排序：published_date desc, id desc（rpad 补齐日期）。
        rows = (
            await db.execute(
                text(
                    'select id, title, ai_insight from papers '
                    "order by rpad(coalesce(published_date,''),10,'-01') desc, id desc limit :n"
                ),
                {'n': limit},
            )
        ).fetchall()
    target = [row for row in rows]
    print(f'前 {limit} 篇用 235B 重新生成：{len(target)} 篇')
    sem = asyncio.Semaphore(CONCURRENCY)
    results = await asyncio.gather(*(process_one(row[0], sem) for row in target))
    done = sum(1 for ok in results if ok)
    print('完成生成:', done)


asyncio.run(main())
