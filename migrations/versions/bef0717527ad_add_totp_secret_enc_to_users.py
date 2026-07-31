"""add totp_secret_enc to users

Revision ID: bef0717527ad
Revises: 1748a68166aa
Create Date: 2026-07-31 17:01:37.608378

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'bef0717527ad'
down_revision = '1748a68166aa'
branch_labels = None
depends_on = None


def upgrade():
    # 僅此欄位；autogenerate 額外偵測到 expenses.last_modified_by 的 FK 漂移（既有欄位、
    # 與本次無關，SQLite batch 建表時本就未顯式建約束），非本 migration 範圍，故手動移除、
    # 只保留 totp_secret_enc 這一欄，避免無關變動夾帶進來。
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('totp_secret_enc', sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('totp_secret_enc')
