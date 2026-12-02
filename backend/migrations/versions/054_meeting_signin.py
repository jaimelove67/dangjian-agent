"""活动扫码签到：签到码与签到记录。

Revision ID: 054_meeting_signin
Revises: 053_qa_session_assistant_domain
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op

revision = "054_meeting_signin"
down_revision = "053_qa_session_assistant_domain"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "meeting_signin_codes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("meeting_id", sa.String(length=36), nullable=False),
        sa.Column("code", sa.String(length=12), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("note", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "meeting_id", name="uq_signin_code_meeting"),
    )
    op.create_index("ix_meeting_signin_codes_tenant_id", "meeting_signin_codes", ["tenant_id"])
    op.create_index("ix_meeting_signin_codes_meeting_id", "meeting_signin_codes", ["meeting_id"])
    op.create_index("ix_signin_code_value", "meeting_signin_codes", ["code"], unique=True)

    op.create_table(
        "meeting_signins",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("meeting_id", sa.String(length=36), nullable=False),
        sa.Column("code", sa.String(length=12), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("phone_tail", sa.String(length=4), nullable=False),
        sa.Column("org_name", sa.String(length=200), nullable=False),
        sa.Column("signed_at", sa.DateTime(), nullable=False),
        sa.Column("client_ip", sa.String(length=64), nullable=False),
        sa.Column("device", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_meeting_signins_tenant_id", "meeting_signins", ["tenant_id"])
    op.create_index("ix_meeting_signins_meeting_id", "meeting_signins", ["meeting_id"])
    op.create_index("ix_signin_meeting_time", "meeting_signins", ["tenant_id", "meeting_id", "signed_at"])
    op.create_index("ix_signin_person", "meeting_signins", ["meeting_id", "name"])


def downgrade() -> None:
    op.drop_index("ix_signin_person", table_name="meeting_signins")
    op.drop_index("ix_signin_meeting_time", table_name="meeting_signins")
    op.drop_index("ix_meeting_signins_meeting_id", table_name="meeting_signins")
    op.drop_index("ix_meeting_signins_tenant_id", table_name="meeting_signins")
    op.drop_table("meeting_signins")

    op.drop_index("ix_signin_code_value", table_name="meeting_signin_codes")
    op.drop_index("ix_meeting_signin_codes_meeting_id", table_name="meeting_signin_codes")
    op.drop_index("ix_meeting_signin_codes_tenant_id", table_name="meeting_signin_codes")
    op.drop_table("meeting_signin_codes")
