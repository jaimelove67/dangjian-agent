"""Add pending agent actions for confirmed draft operations.

Revision ID: 048_qa_agent_actions
Revises: 047_member_material_review
Create Date: 2026-11-17
"""

import sqlalchemy as sa
from alembic import op

revision = "048_qa_agent_actions"
down_revision = "047_member_material_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "qa_agent_actions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=True),
        sa.Column("tool_name", sa.String(length=60), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("args", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("executed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_qa_agent_actions_idempotency"),
    )
    op.create_index(
        "ix_qa_agent_actions_owner",
        "qa_agent_actions",
        ["tenant_id", "user_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_qa_agent_actions_expires",
        "qa_agent_actions",
        ["tenant_id", "status", "expires_at"],
        unique=False,
    )
    op.create_index(
        "ix_qa_agent_actions_user_id",
        "qa_agent_actions",
        ["user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_qa_agent_actions_user_id", table_name="qa_agent_actions")
    op.drop_index("ix_qa_agent_actions_expires", table_name="qa_agent_actions")
    op.drop_index("ix_qa_agent_actions_owner", table_name="qa_agent_actions")
    op.drop_table("qa_agent_actions")
