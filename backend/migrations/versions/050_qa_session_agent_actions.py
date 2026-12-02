"""Keep agent action references on saved QA history.

Revision ID: 050_qa_session_agent_actions
Revises: 049_qa_agent_action_edit
Create Date: 2026-11-17
"""

import sqlalchemy as sa
from alembic import op

revision = "050_qa_session_agent_actions"
down_revision = "049_qa_agent_action_edit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("qa_sessions", sa.Column("agent_action_ids", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("qa_sessions", "agent_action_ids")
