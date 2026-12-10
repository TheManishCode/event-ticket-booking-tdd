"""a booking remembers the charge that paid for it

Revision ID: b8e3f5d17c94
Revises: a4d7e1c83f52
Create Date: 2026-12-11 05:25:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'b8e3f5d17c94'
down_revision: str | Sequence[str] | None = 'a4d7e1c83f52'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Nullable on purpose: every booking made before a provider exists has none."""
    op.add_column('bookings', sa.Column('payment_reference', sa.String(length=128), nullable=True))


def downgrade() -> None:
    op.drop_column('bookings', 'payment_reference')
