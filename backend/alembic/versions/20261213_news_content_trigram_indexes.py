"""Add trigram GIN indexes for news full-text keyword search.

Evidence: `EXPLAIN` on 78,509 news_articles showed keyword search
(`title/content_zh/content/author ILIKE '%term%'`) using the published_at
index with a per-row filter, i.e. a full scan — the title trigram index alone
could not help the OR across the other three columns. As the table grew,
search requests started timing out.

content_zh is empty for ~86% of rows (Chinese-original articles are not
translated), so the real search target is `content`; `content_zh` only serves
translated foreign articles and `author` is a small dimension.
"""

from alembic import op

revision = '20261213_news_content_trigram_indexes'
down_revision = '20261211_search_trigram_indexes'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS pg_trgm')
    op.create_index(
        'idx_news_articles_content_trgm',
        'news_articles',
        ['content'],
        postgresql_using='gin',
        postgresql_ops={'content': 'gin_trgm_ops'},
    )
    op.create_index(
        'idx_news_articles_content_zh_trgm',
        'news_articles',
        ['content_zh'],
        postgresql_using='gin',
        postgresql_ops={'content_zh': 'gin_trgm_ops'},
    )
    op.create_index(
        'idx_news_articles_author_trgm',
        'news_articles',
        ['author'],
        postgresql_using='gin',
        postgresql_ops={'author': 'gin_trgm_ops'},
    )


def downgrade() -> None:
    op.drop_index('idx_news_articles_author_trgm', table_name='news_articles')
    op.drop_index('idx_news_articles_content_zh_trgm', table_name='news_articles')
    op.drop_index('idx_news_articles_content_trgm', table_name='news_articles')
