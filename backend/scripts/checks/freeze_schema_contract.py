"""Regenerate frozen schema contract (business-v25 / compact-v25) after the journals migration.

The business snapshot needs a live PostgreSQL connection for the catalog half;
`model_ddl` is derived purely from the ORM metadata. Run AFTER `alembic upgrade head`
has created the `journals` table and `papers.journal_id` in the target database.

compact-v25 is produced by a targeted merge onto compact-v24: only the `journals`
and `papers` entries and the new foreign key change; every other table, the
foundation objects and the policy sections stay exactly as frozen in v24.

Usage (from backend/, against the migrated DB):

    PYTHONPATH=src:. uv run --no-sync python scripts/checks/freeze_schema_contract.py

The script is read-only against the database (only reads pg_catalog) and writes only
the two frozen JSON files under data/schema/. Review the diff before committing.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

os = __import__('os')
os.environ['APP_ENV'] = 'dev'

from app.business_schema import BUSINESS_TABLES, catalog, model_ddl  # noqa: E402
from app.infrastructure.models.registry import register_sqlalchemy_models  # noqa: E402
from config.database import Base, async_engine  # noqa: E402

SCHEMA_DIR = Path(__file__).resolve().parents[2] / 'data' / 'schema'
BUSINESS_PATH = SCHEMA_DIR / 'business-v25.json'
COMPACT_PATH = SCHEMA_DIR / 'compact-v25.json'
REVISION = '20261220_journals_dimension'
BUSINESS_VERSION = '20261220-business-v25'
COMPACT_VERSION = '20261220-compact-v25'


def to_compact_table(name: str, spec: dict) -> dict:
    """Project a single catalog table into the compact `tables` entry shape."""
    pk_columns = set(spec.get('primary_key') or [])
    columns = []
    for col in spec['columns']:
        entry = {
            'name': col['name'],
            'type': col['type'].replace('character varying', 'varchar'),
            'nullable': col['nullable'],
            'primary_key': col['name'] in pk_columns,
            'old_name': None,
        }
        default = col.get('default')
        if default and default.startswith('nextval'):
            entry['server_default'] = default
        columns.append(entry)
    return {'name': name, 'columns': columns}


async def main() -> None:
    register_sqlalchemy_models()
    async with async_engine.connect() as conn:
        ddl = model_ddl(Base.metadata)
        cat = await conn.run_sync(lambda sync_conn: catalog(sync_conn, BUSINESS_TABLES))
        assert set(ddl) == set(cat) == set(BUSINESS_TABLES)

        business = {
            'version': BUSINESS_VERSION,
            'revision': REVISION,
            'model_ddl': ddl,
            'catalog': cat,
        }
        BUSINESS_PATH.write_text(json.dumps(business, ensure_ascii=False, indent=2), encoding='utf-8')

        changed = await conn.run_sync(lambda sync_conn: catalog(sync_conn, ('journals', 'papers')))
        previous = json.loads((SCHEMA_DIR / 'compact-v24.json').read_text(encoding='utf-8'))
        previous['version'] = COMPACT_VERSION
        previous['runtime_version'] = 'v25'
        previous['business_schema_snapshot'] = 'business-v25.json'

        # Replace the papers entry with the version carrying journal_id, insert journals.
        tables = [t for t in previous['tables'] if t['name'] != 'papers']
        papers = to_compact_table('papers', changed['papers'])
        journals = to_compact_table('journals', changed['journals'])
        insert_at = next(i for i, t in enumerate(tables) if t['name'] == 'sys_user')
        tables.insert(insert_at, papers)
        tables.insert(insert_at, journals)
        previous['tables'] = tables

        # Add the new papers.journal_id -> journals foreign key.
        papers_fks = [fk for fk in changed['papers']['foreign_keys'] if fk['columns'] == ['journal_id']]
        assert len(papers_fks) == 1, papers_fks
        fk = papers_fks[0]
        previous['foreign_keys'].append(
            {'table': 'papers', 'columns': fk['columns'], 'target': fk['target'], 'target_columns': fk['target_columns']}
        )

        # journals joins the shared business_id_seq and the audit timestamp policy.
        policy = previous['business_id_policy']
        if 'journals' not in policy['tables']:
            policy['tables'] = sorted([*policy['tables'], 'journals'])
        sequence = previous['sequences'][0]
        if 'journals' not in sequence['shared_by']:
            sequence['shared_by'] = sorted([*sequence['shared_by'], 'journals'])
        audit = previous['audit_timestamp_policy']
        if 'journals' not in audit['tables']:
            audit['tables'] = sorted([*audit['tables'], 'journals'])
            audit['fields'] = sorted([*audit['fields'], ['journals', 'created_at'], ['journals', 'updated_at']])
            audit['field_count'] = len(audit['fields'])

        COMPACT_PATH.write_text(json.dumps(previous, ensure_ascii=False, indent=2), encoding='utf-8')

    print('Wrote', BUSINESS_PATH.name, 'and', COMPACT_PATH.name)
    print('Remaining: run the schema contract tests and confirm Alembic has zero diff.')


if __name__ == '__main__':
    asyncio.run(main())
