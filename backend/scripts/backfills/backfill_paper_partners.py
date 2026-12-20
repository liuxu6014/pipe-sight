"""一次性补全：给论文重新提取 partners/cooperation（潜在合作高校及科研院所、合作方向）。

只回填 ai_insight 中缺失或为空的 partners/cooperation；已有非空字段保留，新非空字段合并。
游标 id 递减（新论文优先），失败记录下轮重试。每批独立会话保证并发安全。
"""

import asyncio
import os

os.environ['APP_ENV'] = 'dockerpg'

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402

from app.infrastructure.models.registry import register_sqlalchemy_models  # noqa: E402
from app.intelligence.models.content import PipelinePaper  # noqa: E402
from app.intelligence.services.entities import EntityExtractionService  # noqa: E402
from config.database import AsyncSessionLocal  # noqa: E402

CONCURRENCY = 6
MAX_ROUNDS = 3
POLL = 64  # 每轮拉取量

# 用 Qwen3-235B 生成（多文本模型并存时 enrich 需显式绑定模型）。
MODEL_ID = 3


async def process_one(paper_id, sem, *, round_no):
    """独立会话内：加载论文 → enrich → 合并 ai_insight → commit。返回是否补全。"""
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
                if not enrichment:
                    return False
                insight = enrichment.get('ai_insight')
                if not insight:
                    return False
                existing = paper.ai_insight if isinstance(paper.ai_insight, dict) else {}
                merged = {**existing, **{key: value for key, value in insight.items() if value is not None}}
                if not merged:
                    return False
                paper.ai_insight = merged
                await db.commit()
                return True
        except Exception:  # noqa: BLE001
            return False


async def main() -> None:
    register_sqlalchemy_models()
    cond = (
        "ai_insight is null or ai_insight->>'partners' is null or ai_insight->>'partners' = '' "
        "or ai_insight->>'cooperation' is null or ai_insight->>'cooperation' = ''"
    )
    async with AsyncSessionLocal() as db:
        total = (await db.execute(text(f'select count(*) from papers where {cond}'))).scalar_one()
    print('待补全论文:', total)
    sem = asyncio.Semaphore(CONCURRENCY)
    filled = 0
    for round_no in range(1, MAX_ROUNDS + 1):
        round_filled = 0
        last_id = None
        while True:
            async with AsyncSessionLocal() as db:
                sql = f'select id from papers where {cond}'
                if last_id is not None:
                    sql += f' and id < {last_id}'
                sql += ' order by id desc limit :n'
                ids = [row[0] for row in (await db.execute(text(sql), {'n': POLL})).fetchall()]
            if not ids:
                break
            last_id = ids[-1]
            results = await asyncio.gather(*(process_one(i, sem, round_no=round_no) for i in ids))
            round_filled += sum(1 for ok in results if ok)
            filled += sum(1 for ok in results if ok)
            print(f'round {round_no}: 已补 {round_filled}，累计 {filled}')
        if not round_filled:
            break
    print('完成，累计补全:', filled)


asyncio.run(main())
