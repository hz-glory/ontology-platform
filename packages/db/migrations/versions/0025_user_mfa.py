"""User identity baseline: TOTP MFA fields (P0-7).

``mfa_secret`` holds a Fernet-encrypted base32 secret derived from the
deployment JWT secret; ``mfa_recovery_codes`` holds SHA-256 hashes of the
one-time recovery codes (never the plaintext, which is shown once).

Revision ID: 0025_user_mfa
Revises: 0024_notifications
Create Date: 2026-11-21

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0025_user_mfa"
down_revision: str | None = "0024_notifications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("mfa_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("users", sa.Column("mfa_secret", sa.String(512), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "mfa_recovery_codes",
            JSONB,
            nullable=False,
            server_default="[]",
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "mfa_recovery_codes")
    op.drop_column("users", "mfa_secret")
    op.drop_column("users", "mfa_enabled")
