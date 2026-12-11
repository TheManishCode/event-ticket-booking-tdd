"""an account's authenticator can be locked after too many failed sign-ins

Revision ID: d5b9c3f7e226
Revises: c4a8b2e6d915
Create Date: 2026-12-11 08:26:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'd5b9c3f7e226'
down_revision: str | Sequence[str] | None = 'c4a8b2e6d915'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Nullable, and nothing is backfilled: no account has reached the ceiling yet."""
    op.add_column(
        'users',
        sa.Column('mfa_locked_at', sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('users', 'mfa_locked_at')
