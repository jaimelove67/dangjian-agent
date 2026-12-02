"""Add station-internal notifications and read receipts.

Revision ID: 051_internal_notifications
Revises: 050_qa_session_agent_actions
Create Date: 2026-11-17
"""

import sqlalchemy as sa
from alembic import op

revision = "051_internal_notifications"
down_revision = "050_qa_session_agent_actions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "internal_notifications",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("sender_id", sa.String(length=36), nullable=False),
        sa.Column("sender_name", sa.String(length=100), nullable=False, server_default=""),
        sa.Column("org_unit_id", sa.String(length=36), nullable=True),
        sa.Column("recipient_id", sa.String(length=36), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("category", sa.String(length=30), nullable=False, server_default="reminder"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="sent"),
        sa.Column("withdrawn_at", sa.DateTime(), nullable=True),
        sa.Column("withdrawn_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_internal_notifications_created",
        "internal_notifications",
        ["tenant_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_internal_notifications_org",
        "internal_notifications",
        ["tenant_id", "org_unit_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_internal_notifications_recipient",
        "internal_notifications",
        ["tenant_id", "recipient_id"],
        unique=False,
    )
    op.create_index(
        "ix_internal_notifications_sender_id",
        "internal_notifications",
        ["sender_id"],
        unique=False,
    )

    op.create_table(
        "internal_notification_reads",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("notification_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("read_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "notification_id", "user_id", name="uq_internal_notification_read"
        ),
    )
    op.create_index(
        "ix_internal_notification_reads_user",
        "internal_notification_reads",
        ["tenant_id", "user_id", "read_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_internal_notification_reads_user", table_name="internal_notification_reads")
    op.drop_table("internal_notification_reads")
    op.drop_index("ix_internal_notifications_sender_id", table_name="internal_notifications")
    op.drop_index("ix_internal_notifications_recipient", table_name="internal_notifications")
    op.drop_index("ix_internal_notifications_org", table_name="internal_notifications")
    op.drop_index("ix_internal_notifications_created", table_name="internal_notifications")
    op.drop_table("internal_notifications")
