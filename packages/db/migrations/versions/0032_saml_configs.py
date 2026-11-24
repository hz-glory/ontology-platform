"""SAML 2.0 service-provider configuration and JIT provisioning (P1-7c).

Each tenant may configure one SAML IdP. The ACS endpoint verifies the signed
XML assertion with the configured IdP certificate, maps attributes to a local
user and tenant role, and issues the standard ODP session token pair.

Revision ID: 0032_saml_configs
Revises: 0031_scim_tokens
Create Date: 2026-11-24

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0032_saml_configs"
down_revision: str | None = "0031_scim_tokens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "saml_configs",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("entity_id", sa.String(500), nullable=False),
        sa.Column("sso_url", sa.String(1000), nullable=False),
        sa.Column("idp_entity_id", sa.String(500), nullable=False),
        sa.Column("certificate_pem", sa.Text(), nullable=False),
        sa.Column("attribute_map", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("default_role", sa.String(32), nullable=False, server_default="viewer"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", name="uq_saml_configs_tenant"),
    )


def downgrade() -> None:
    op.drop_table("saml_configs")
