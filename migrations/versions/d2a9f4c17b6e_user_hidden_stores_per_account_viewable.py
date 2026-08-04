"""user_hidden_stores：店別可視改成每帳號獨立（取代全域 stores.viewable）

Revision ID: d2a9f4c17b6e
Revises: 47b6cce873d7
Create Date: 2026-08-04

"""
from alembic import op
import sqlalchemy as sa


revision = 'd2a9f4c17b6e'
down_revision = '47b6cce873d7'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'user_hidden_stores',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('store_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.ForeignKeyConstraint(['store_id'], ['stores.id']),
        sa.PrimaryKeyConstraint('user_id', 'store_id'),
    )
    # 資料轉移：把舊全域「不可視(viewable=False)」的店，對每位現任經理(super_admin)各補一列隱藏，
    # 保留原本「大家都看不到」的效果；之後移除全域欄位。
    bind = op.get_bind()
    hidden = [r[0] for r in bind.execute(
        sa.text("SELECT id FROM stores WHERE viewable = :f"), {"f": False})]
    if hidden:
        supers = [r[0] for r in bind.execute(
            sa.text("SELECT id FROM users WHERE role = 'super_admin'"))]
        for sid in hidden:
            for uid in supers:
                bind.execute(
                    sa.text("INSERT INTO user_hidden_stores (user_id, store_id) "
                            "VALUES (:u, :s)"), {"u": uid, "s": sid})
    with op.batch_alter_table('stores', schema=None) as batch_op:
        batch_op.drop_column('viewable')


def downgrade():
    with op.batch_alter_table('stores', schema=None) as batch_op:
        batch_op.add_column(sa.Column(
            'viewable', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.drop_table('user_hidden_stores')
