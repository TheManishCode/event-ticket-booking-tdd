"""add two-step sign-in

Revision ID: a4d7e1c83f52
Revises: f3c8a1b6d427
Create Date: 2026-12-11 05:10:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'a4d7e1c83f52'
down_revision: str | Sequence[str] | None = 'f3c8a1b6d427'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Enrolment state on the account, and one row per recovery code."""
    op.add_column('users', sa.Column('totp_secret', sa.String(length=64), nullable=True))
    op.add_column('users', sa.Column('mfa_enabled_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('users', sa.Column('totp_last_counter', sa.BigInteger(), nullable=True))
    op.create_table(
        'recovery_codes',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('code_hash', sa.String(length=64), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code_hash'),
    )
    op.create_index('ix_recovery_codes_user_id', 'recovery_codes', ['user_id'])
    op.create_index('ix_recovery_codes_code_hash', 'recovery_codes', ['code_hash'])


def downgrade() -> None:
    op.drop_index('ix_recovery_codes_code_hash', table_name='recovery_codes')
    op.drop_index('ix_recovery_codes_user_id', table_name='recovery_codes')
    op.drop_table('recovery_codes')
    op.drop_column('users', 'totp_last_counter')
    op.drop_column('users', 'mfa_enabled_at')
    op.drop_column('users', 'totp_secret')
