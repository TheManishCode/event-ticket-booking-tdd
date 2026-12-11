"""add payment webhook events

Revision ID: g7f2b9d4c118
Revises: e6c1d4a8b337
Create Date: 2026-12-11 22:10:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'g7f2b9d4c118'
down_revision: str | Sequence[str] | None = 'e6c1d4a8b337'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """One row per provider event, keyed by the provider's own id."""
    op.create_table(
        'payment_webhook_events',
        sa.Column('event_id', sa.String(length=128), nullable=False),
        sa.Column('event_type', sa.String(length=64), nullable=False),
        sa.Column('booking_id', sa.Uuid(), nullable=True),
        sa.Column('reference', sa.String(length=128), nullable=True),
        sa.Column('amount', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('received_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('event_id'),
    )
    op.create_index('ix_payment_webhook_events_booking_id', 'payment_webhook_events', ['booking_id'])


def downgrade() -> None:
    op.drop_index('ix_payment_webhook_events_booking_id', table_name='payment_webhook_events')
    op.drop_table('payment_webhook_events')
