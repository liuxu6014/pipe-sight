"""Add trigram GIN indexes to speed keyword and institution search.

Evidence: `EXPLAIN (ANALYZE)` on 24,964 papers showed keyword search at ~1.1s and
institution filter at ~0.5s, both sequential scans (no GIN index existed). These
indexes let `ILIKE '%term%'` and `ai_insight->>'partners' ILIKE '%term%'` use a
bitmap index scan (terms >= 3 characters; shorter terms still fall back to scan).

Note: `CREATE EXTENSION pg_trgm` may require superuser on the target database.
"""

from alembic import op

revision = '20261211_search_trigram_indexes'
down_revision = '20261122_report_assets_caption'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS pg_trgm')
    op.create_index(
        'idx_papers_title_trgm',
        'papers',
        ['title'],
        postgresql_using='gin',
        postgresql_ops={'title': 'gin_trgm_ops'},
    )
    op.create_index(
        'idx_papers_abstract_trgm',
        'papers',
        ['abstract'],
        postgresql_using='gin',
        postgresql_ops={'abstract': 'gin_trgm_ops'},
    )
    # 中文检索实际命中 title_zh / abstract_zh（100% 覆盖），必须索引，否则中文关键词仍全表扫描。
    op.create_index(
        'idx_papers_title_zh_trgm',
        'papers',
        ['title_zh'],
        postgresql_using='gin',
        postgresql_ops={'title_zh': 'gin_trgm_ops'},
    )
    op.create_index(
        'idx_papers_abstract_zh_trgm',
        'papers',
        ['abstract_zh'],
        postgresql_using='gin',
        postgresql_ops={'abstract_zh': 'gin_trgm_ops'},
    )
    # 作者与期刊：关键词搜索含 authors，列表筛选含 journal 模糊匹配。
    op.create_index(
        'idx_papers_authors_trgm',
        'papers',
        ['authors'],
        postgresql_using='gin',
        postgresql_ops={'authors': 'gin_trgm_ops'},
    )
    op.create_index(
        'idx_papers_journal_trgm',
        'papers',
        ['journal'],
        postgresql_using='gin',
        postgresql_ops={'journal': 'gin_trgm_ops'},
    )
    op.create_index(
        'idx_news_articles_title_trgm',
        'news_articles',
        ['title'],
        postgresql_using='gin',
        postgresql_ops={'title': 'gin_trgm_ops'},
    )
    # Institution filter (feature: 潜在合作机构) reads ai_insight->>'partners' / 'institutions'.
    op.execute("CREATE INDEX idx_papers_partners_trgm ON papers USING gin ((ai_insight->>'partners') gin_trgm_ops)")
    op.execute("CREATE INDEX idx_papers_institutions_trgm ON papers USING gin ((ai_insight->>'institutions') gin_trgm_ops)")


def downgrade() -> None:
    op.execute('DROP INDEX IF EXISTS idx_papers_partners_trgm')
    op.execute('DROP INDEX IF EXISTS idx_papers_institutions_trgm')
    op.drop_index('idx_news_articles_title_trgm', table_name='news_articles')
    op.drop_index('idx_papers_journal_trgm', table_name='papers')
    op.drop_index('idx_papers_authors_trgm', table_name='papers')
    op.drop_index('idx_papers_abstract_zh_trgm', table_name='papers')
    op.drop_index('idx_papers_title_zh_trgm', table_name='papers')
    op.drop_index('idx_papers_abstract_trgm', table_name='papers')
    op.drop_index('idx_papers_title_trgm', table_name='papers')
