"""tech-debt: expenses.last_modified_by FK + drop login_locks.lock_count

Revision ID: 47b6cce873d7
Revises: bef0717527ad
Create Date: 2026-07-31 18:37:14.976197

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '47b6cce873d7'
down_revision = 'bef0717527ad'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('expenses', schema=None) as batch_op:
        batch_op.create_foreign_key(
            'fk_expenses_last_modified_by_users', 'users', ['last_modified_by'], ['id'])

    with op.batch_alter_table('login_locks', schema=None) as batch_op:
        batch_op.drop_column('lock_count')


def downgrade():
    with op.batch_alter_table('login_locks', schema=None) as batch_op:
        batch_op.add_column(sa.Column('lock_count', sa.INTEGER(), nullable=False, server_default='0'))

    with op.batch_alter_table('expenses', schema=None) as batch_op:
        batch_op.drop_constraint('fk_expenses_last_modified_by_users', type_='foreignkey')
