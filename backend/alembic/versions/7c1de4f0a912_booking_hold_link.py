"""booking hold link

Revision ID: 7c1de4f0a912
Revises: 9f1c4d2a7b30
Create Date: 2026-12-11 03:10:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '7c1de4f0a912'
down_revision: str | Sequence[str] | None = '9f1c4d2a7b30'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Link a booking to the hold it came from, and let the database refuse a second one."""
    op.add_column('bookings', sa.Column('hold_id', sa.Uuid(), nullable=True))
    op.create_foreign_key('fk_bookings_hold', 'bookings', 'holds', ['hold_id'], ['id'], ondelete='SET NULL')
    op.create_unique_constraint('uq_bookings_hold', 'bookings', ['hold_id'])


def downgrade() -> None:
    """Drop the link."""
    op.drop_constraint('uq_bookings_hold', 'bookings', type_='unique')
    op.drop_constraint('fk_bookings_hold', 'bookings', type_='foreignkey')
    op.drop_column('bookings', 'hold_id')
