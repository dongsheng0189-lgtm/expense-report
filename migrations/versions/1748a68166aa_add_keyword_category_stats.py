"""add keyword_category_stats (P3 classification feedback)

Revision ID: 1748a68166aa
Revises: 7c334fbf38e2
Create Date: 2026-07-27

"""
from alembic import op
import sqlalchemy as sa

revision = '1748a68166aa'
down_revision = '7c334fbf38e2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'keyword_category_stats',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('keyword', sa.String(length=100), nullable=False),
        sa.Column('category_id', sa.Integer(), nullable=False),
        sa.Column('count', sa.Integer(), nullable=False),
        sa.Column('pinned', sa.Boolean(), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['category_id'], ['categories.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('keyword', 'category_id', name='uq_kw_cat'),
    )
    with op.batch_alter_table('keyword_category_stats', schema=None) as batch_op:
        batch_op.create_index('ix_keyword_category_stats_keyword', ['keyword'])


def downgrade():
    with op.batch_alter_table('keyword_category_stats', schema=None) as batch_op:
        batch_op.drop_index('ix_keyword_category_stats_keyword')
    op.drop_table('keyword_category_stats')
