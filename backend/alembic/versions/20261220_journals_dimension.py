"""Add journals dimension table and papers.journal_id reference."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '20261220_journals_dimension'
down_revision = '20261213_news_content_trigram_indexes'
branch_labels = None
depends_on = None

BEIJING_NOW = "date_trunc('second', CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Shanghai')"


def upgrade() -> None:
    op.create_table(
        'journals',
        sa.Column(
            'id',
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("nextval('business_id_seq'::regclass)"),
        ),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column(
            'created_at',
            postgresql.TIMESTAMP(precision=0, timezone=False),
            nullable=False,
            server_default=sa.text(BEIJING_NOW),
        ),
        sa.Column(
            'updated_at',
            postgresql.TIMESTAMP(precision=0, timezone=False),
            nullable=False,
            server_default=sa.text(BEIJING_NOW),
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint('length(trim(name)) > 0', name='ck_journals_name'),
    )
    op.create_index('uk_journals_name', 'journals', ['name'], unique=True)

    op.add_column('papers', sa.Column('journal_id', sa.BigInteger(), nullable=True))
    op.create_foreign_key('fk_papers_journal_id', 'papers', 'journals', ['journal_id'], ['id'], ondelete='SET NULL')
    op.create_index('idx_papers_journal_id', 'papers', ['journal_id'])


def downgrade() -> None:
    raise RuntimeError('Restore the verified backup; downgrade would discard saved journal references.')
