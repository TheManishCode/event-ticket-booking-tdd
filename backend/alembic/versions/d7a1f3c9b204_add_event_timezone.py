"""add an event timezone

Revision ID: d7a1f3c9b204
Revises: c5d2e8f1a903
Create Date: 2026-12-11 04:20:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd7a1f3c9b204'
down_revision: str | Sequence[str] | None = 'c5d2e8f1a903'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Every event carries the zone its times are shown in.

    A venue is a string, so the zone cannot be derived from it: a show in London
    and a show in Bengaluru have the same schema and different clocks. Existing
    rows take the zone the demo data was always shown in.
    """
    op.add_column(
        'events',
        sa.Column('timezone', sa.String(length=64), nullable=False, server_default='Asia/Kolkata'),
    )


def downgrade() -> None:
    op.drop_column('events', 'timezone')
