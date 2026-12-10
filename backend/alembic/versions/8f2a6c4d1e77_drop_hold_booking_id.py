"""drop hold booking id

Revision ID: 8f2a6c4d1e77
Revises: 7c1de4f0a912
Create Date: 2026-12-11 03:20:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '8f2a6c4d1e77'
down_revision: str | Sequence[str] | None = '7c1de4f0a912'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """One direction is enough: bookings.hold_id is the authoritative link.

    Two foreign keys pointing at each other cannot be ordered for a truncate, a
    drop or a restore, and only one of them carries the unique guarantee.
    """
    op.drop_constraint('holds_booking_id_fkey', 'holds', type_='foreignkey')
    op.drop_column('holds', 'booking_id')


def downgrade() -> None:
    """Restore the reverse link."""
    op.add_column('holds', sa.Column('booking_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(
        'holds_booking_id_fkey', 'holds', 'bookings', ['booking_id'], ['id'], ondelete='SET NULL'
    )
