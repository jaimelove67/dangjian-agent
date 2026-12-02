"""Add editable confirmation fields to pending agent actions.

Revision ID: 049_qa_agent_action_edit
Revises: 048_qa_agent_actions
Create Date: 2026-11-17
"""

import sqlalchemy as sa
from alembic import op

revision = "049_qa_agent_action_edit"
down_revision = "048_qa_agent_actions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("qa_agent_actions", sa.Column("confirmed_args", sa.JSON(), nullable=True))
    op.add_column("qa_agent_actions", sa.Column("edited_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("qa_agent_actions", "edited_at")
    op.drop_column("qa_agent_actions", "confirmed_args")
