"""add stores.allowed_ips (location gate)

Revision ID: b6801343261e
Revises: f0c3d91119b2
Create Date: 2026-07-24 12:57:29.642559

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b6801343261e'
down_revision = 'f0c3d91119b2'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('stores', schema=None) as batch_op:
        batch_op.add_column(sa.Column('allowed_ips', sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table('stores', schema=None) as batch_op:
        batch_op.drop_column('allowed_ips')
