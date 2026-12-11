"""rate limit hits, so a budget is shared by every process

Revision ID: a2c7d9e4f615
Revises: b8e3f5d17c94
Create Date: 2026-12-11 05:57:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'a2c7d9e4f615'
down_revision: str | Sequence[str] | None = 'b8e3f5d17c94'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Rows are pruned per key as each window is consulted, so this stays small."""
    op.create_table(
        'rate_limit_hits',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('key', sa.String(length=255), nullable=False),
        sa.Column('hit_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_rate_limit_hits_key_hit_at', 'rate_limit_hits', ['key', 'hit_at'])


def downgrade() -> None:
    op.drop_index('ix_rate_limit_hits_key_hit_at', table_name='rate_limit_hits')
    op.drop_table('rate_limit_hits')
