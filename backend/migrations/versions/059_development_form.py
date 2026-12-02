"""培养考察登记表栏目映射表。

Revision ID: 059
Revises: 058
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "059_development_form"
down_revision = "058_party_fee"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "development_form_mappings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("form_name", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("form_issuer", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("columns", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_by", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", name="uq_development_form_tenant"),
    )
    op.create_index(
        "ix_development_form_mappings_tenant_id",
        "development_form_mappings",
        ["tenant_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_development_form_mappings_tenant_id",
        table_name="development_form_mappings",
    )
    op.drop_table("development_form_mappings")
