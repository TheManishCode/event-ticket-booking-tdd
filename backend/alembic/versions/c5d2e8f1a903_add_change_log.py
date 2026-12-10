"""add change log

Revision ID: c5d2e8f1a903
Revises: b41c7d9e2a10
Create Date: 2026-12-11 04:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c5d2e8f1a903'
down_revision: str | Sequence[str] | None = 'b41c7d9e2a10'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """One row per administrator action, with the numbers where there are numbers."""
    op.create_table(
        'change_log',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('actor_id', sa.Uuid(), nullable=True),
        sa.Column('actor_email', sa.String(length=320), nullable=False),
        sa.Column('action', sa.String(length=64), nullable=False),
        sa.Column('target_type', sa.String(length=32), nullable=False),
        sa.Column('target_id', sa.Uuid(), nullable=False),
        sa.Column('details', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['actor_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_change_log_actor_id', 'change_log', ['actor_id'])
    op.create_index('ix_change_log_action', 'change_log', ['action'])
    op.create_index('ix_change_log_target_id', 'change_log', ['target_id'])
    op.create_index('ix_change_log_created_at', 'change_log', ['created_at'])


def downgrade() -> None:
    op.drop_index('ix_change_log_created_at', table_name='change_log')
    op.drop_index('ix_change_log_target_id', table_name='change_log')
    op.drop_index('ix_change_log_action', table_name='change_log')
    op.drop_index('ix_change_log_actor_id', table_name='change_log')
    op.drop_table('change_log')
