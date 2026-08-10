"""audit_log: actor_role (寫入當下的 actor 角色，單據歷程匿名判斷用)

Revision ID: de8d03ade29b
Revises: efc4fd7274e2
Create Date: 2026-08-10 14:38:19.208978

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'de8d03ade29b'
down_revision = 'efc4fd7274e2'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('audit_log', schema=None) as batch_op:
        # nullable=True 且**不 backfill**：既有 log 無從得知寫入當下的角色，硬填會造假歷史。
        # NULL 的既有 log 由判斷端退回舊的動作清單（見 app/expenses/routes.py _hide_log_actor）。
        batch_op.add_column(sa.Column('actor_role', sa.String(length=16), nullable=True))


def downgrade():
    with op.batch_alter_table('audit_log', schema=None) as batch_op:
        batch_op.drop_column('actor_role')
