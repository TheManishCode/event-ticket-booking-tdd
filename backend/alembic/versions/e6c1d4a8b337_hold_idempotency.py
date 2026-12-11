"""a hold remembers the caller's idempotency key

Revision ID: e6c1d4a8b337
Revises: d5b9c3f7e226
Create Date: 2026-12-11 08:31:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'e6c1d4a8b337'
down_revision: str | Sequence[str] | None = 'd5b9c3f7e226'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Nullable, and unique per account when present, exactly like a booking's."""
    op.add_column('holds', sa.Column('idempotency_key', sa.String(length=128), nullable=True))
    op.create_unique_constraint(
        'uq_holds_user_idempotency', 'holds', ['user_id', 'idempotency_key']
    )


def downgrade() -> None:
    op.drop_constraint('uq_holds_user_idempotency', 'holds', type_='unique')
    op.drop_column('holds', 'idempotency_key')
