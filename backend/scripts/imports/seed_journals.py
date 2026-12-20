"""Seed the journals dimension and backfill papers.journal_id from the normalization map.

Reads the raw→canonical journal mapping CSV (原期刊名 → 规范后期刊名), upserts the
canonical names into `journals`, then backfills `papers.journal_id` for papers whose
raw `journal` matches a mapping entry. Only fills empty `journal_id`; existing values
are left untouched, so the script is idempotent and safe to re-run.

Dry-run by default; `--apply` writes. Targets only the production DB
(172.16.4.183/pipesight) via APP_ENV=dockerpg.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import os
from pathlib import Path

os.environ['APP_ENV'] = 'dev'  # noqa: E402  # .env.dev 指向 183/pipesight

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

from app.infrastructure.models.registry import register_sqlalchemy_models  # noqa: E402
from app.intelligence.models.content import Journal, PipelinePaper  # noqa: E402
from config.database import AsyncSessionLocal  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CSV = REPO_ROOT / 'docs' / '期刊名规范化映射_20261215.csv'
BATCH = 500


def load_map(csv_path: Path) -> dict[str, str]:
    raw_to_canonical: dict[str, str] = {}
    with csv_path.open(encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f):
            raw = (row.get('原期刊名') or '').strip()
            canonical = (row.get('规范后期刊名') or '').strip()
            if raw and canonical:
                raw_to_canonical[raw] = canonical
    return raw_to_canonical


async def main(csv_path: Path, apply: bool) -> None:
    register_sqlalchemy_models()
    raw_to_canonical = load_map(csv_path)
    canonical_names = sorted(set(raw_to_canonical.values()))
    print(f'映射 {len(raw_to_canonical)} 条；规范期刊 {len(canonical_names)} 个')

    async with AsyncSessionLocal() as db:
        if canonical_names:
            stmt = pg_insert(Journal.__table__).values(
                [{'name': name} for name in canonical_names]
            ).on_conflict_do_nothing(index_elements=['name'])
            if apply:
                await db.execute(stmt)

        name_to_id = {name: jid for name, jid in (await db.execute(select(Journal.name, Journal.id))).all()}
        print(f'journals 现有 {len(name_to_id)} 行')

        total = (
            await db.execute(
                text("select count(*) from papers where journal is not null and trim(journal) <> '' and journal_id is null")
            )
        ).scalar_one()
        filled = 0
        matched = 0
        unmatched = 0
        print(f'待回填论文 {total} 篇')

        last_id = None
        while True:
            stmt = (
                select(PipelinePaper.id, PipelinePaper.journal)
                .where(PipelinePaper.journal.is_not(None), PipelinePaper.journal_id.is_(None))
                .order_by(PipelinePaper.id)
                .limit(BATCH)
            )
            if last_id is not None:
                stmt = stmt.where(PipelinePaper.id > last_id)
            rows = (await db.execute(stmt)).all()
            if not rows:
                break
            last_id = rows[-1][0]
            for pid, journal in rows:
                key = (journal or '').strip()
                canonical = raw_to_canonical.get(key)
                if canonical is None:
                    unmatched += 1
                    continue
                matched += 1
                jid = name_to_id.get(canonical)
                if apply and jid is not None:
                    paper = (await db.execute(select(PipelinePaper).where(PipelinePaper.id == pid))).scalars().first()
                    if paper is not None:
                        paper.journal_id = jid
                        filled += 1
            if apply:
                await db.commit()
            print(f'  处理到 id={last_id}；命中 {matched}、未命中 {unmatched}')

        print(f'完成：命中 {matched}、未命中 {unmatched}；' + ('已写入 journal_id' if apply else 'dry-run 未写入'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Seed journals and backfill papers.journal_id')
    parser.add_argument('--csv', default=str(DEFAULT_CSV), help='原期刊名→规范后期刊名 CSV 路径')
    parser.add_argument('--apply', action='store_true', help='写入数据库（默认 dry-run）')
    args = parser.parse_args()
    asyncio.run(main(Path(args.csv), args.apply))
