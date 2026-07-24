"""add users.deleted_at (soft delete)

Revision ID: f0c3d91119b2
Revises: b93e840aef5c
Create Date: 2026-07-24 11:40:41.349829

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f0c3d91119b2'
down_revision = 'b93e840aef5c'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('deleted_at', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('deleted_at')
