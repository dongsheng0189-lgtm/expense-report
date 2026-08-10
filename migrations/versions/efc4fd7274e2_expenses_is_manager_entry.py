"""expenses: is_manager_entry (主管自建單標記)

Revision ID: efc4fd7274e2
Revises: d2a9f4c17b6e
Create Date: 2026-08-10 12:02:32.202868

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'efc4fd7274e2'
down_revision = 'd2a9f4c17b6e'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('expenses', schema=None) as batch_op:
        # NOT NULL 一定要給 server_default，否則既有 row 補不出值、prod 升版直接失敗。
        # 用 sa.false() 而非 sa.text('0')：Postgres 不吃 '0'（同 is_no_receipt 的先例）。
        batch_op.add_column(sa.Column('is_manager_entry', sa.Boolean(),
                                      nullable=False, server_default=sa.false()))


def downgrade():
    with op.batch_alter_table('expenses', schema=None) as batch_op:
        batch_op.drop_column('is_manager_entry')
