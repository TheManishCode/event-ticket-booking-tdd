"""add an event format and a joining link

Revision ID: e9b2c4d7a115
Revises: d7a1f3c9b204
Create Date: 2026-12-11 04:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'e9b2c4d7a115'
down_revision: str | Sequence[str] | None = 'd7a1f3c9b204'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """An event says whether it is somewhere or online, and online has a link.

    Existing rows are in person, which is what every row so far was: the venue
    column was the only place a location could live.
    """
    op.add_column(
        'events',
        sa.Column('format', sa.String(length=16), nullable=False, server_default='in_person'),
    )
    op.add_column('events', sa.Column('join_url', sa.String(length=2048), nullable=True))
    op.create_check_constraint('ck_events_format_known', 'events', "format in ('in_person','online')")


def downgrade() -> None:
    op.drop_constraint('ck_events_format_known', 'events', type_='check')
    op.drop_column('events', 'join_url')
    op.drop_column('events', 'format')
