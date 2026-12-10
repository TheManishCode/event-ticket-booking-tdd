"""add auth sessions

Revision ID: b41c7d9e2a10
Revises: 8f2a6c4d1e77
Create Date: 2026-12-11 03:40:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b41c7d9e2a10'
down_revision: str | Sequence[str] | None = '8f2a6c4d1e77'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """One row per signed-in device, so signing out can end the session.

    The refresh token is stored as a SHA-256 digest: a dump of this table must not
    be a set of working keys. `previous_hash` is what lets a replay of a rotated
    token be recognised and the session ended.
    """
    op.create_table(
        'auth_sessions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('refresh_hash', sa.String(length=64), nullable=True),
        sa.Column('previous_hash', sa.String(length=64), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('last_used_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_auth_sessions_user_id', 'auth_sessions', ['user_id'])
    op.create_index('ix_auth_sessions_expires_at', 'auth_sessions', ['expires_at'])
    op.create_index('ix_auth_sessions_previous_hash', 'auth_sessions', ['previous_hash'])
    op.create_index('ix_auth_sessions_refresh_hash', 'auth_sessions', ['refresh_hash'], unique=True)


def downgrade() -> None:
    """Drop the session table; tokens then live until they expire again."""
    op.drop_index('ix_auth_sessions_refresh_hash', table_name='auth_sessions')
    op.drop_index('ix_auth_sessions_previous_hash', table_name='auth_sessions')
    op.drop_index('ix_auth_sessions_expires_at', table_name='auth_sessions')
    op.drop_index('ix_auth_sessions_user_id', table_name='auth_sessions')
    op.drop_table('auth_sessions')
