"""党费缴纳台账表。

Revision ID: 058
Revises: 057
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "058_party_fee"
down_revision = "057_attendance_marks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "party_fee_payments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("profile_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False, server_default=""),
        sa.Column("member_no", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("org_unit_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("org_name", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("amount", sa.Numeric(precision=10, scale=2), nullable=False, server_default="0"),
        sa.Column("paid_at", sa.DateTime(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="import"),
        sa.Column("method", sa.String(length=20), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("recorded_by", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "profile_id", "period", name="uq_party_fee_person_period"
        ),
    )
    op.create_index("ix_party_fee_payments_tenant_id", "party_fee_payments", ["tenant_id"])
    op.create_index("ix_party_fee_payments_profile_id", "party_fee_payments", ["profile_id"])
    op.create_index(
        "ix_party_fee_period_org",
        "party_fee_payments",
        ["tenant_id", "period", "org_unit_id"],
    )
    op.create_index("ix_party_fee_profile", "party_fee_payments", ["profile_id", "period"])


def downgrade() -> None:
    op.drop_index("ix_party_fee_profile", table_name="party_fee_payments")
    op.drop_index("ix_party_fee_period_org", table_name="party_fee_payments")
    op.drop_index("ix_party_fee_payments_profile_id", table_name="party_fee_payments")
    op.drop_index("ix_party_fee_payments_tenant_id", table_name="party_fee_payments")
    op.drop_table("party_fee_payments")
