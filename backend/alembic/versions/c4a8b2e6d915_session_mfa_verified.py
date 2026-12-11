"""a session records when it proved a second factor

Revision ID: c4a8b2e6d915
Revises: a2c7d9e4f615
Create Date: 2026-12-11 07:56:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'c4a8b2e6d915'
down_revision: str | Sequence[str] | None = 'a2c7d9e4f615'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Nullable: every session that exists now proved nothing, which is the truth.

    No backfill is possible and none is wanted. A session row written before this
    column existed carries no evidence that a second factor was presented, so it
    reads as unproved, which is exactly what it is.
    """
    op.add_column(
        'auth_sessions',
        sa.Column('mfa_verified_at', sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('auth_sessions', 'mfa_verified_at')
