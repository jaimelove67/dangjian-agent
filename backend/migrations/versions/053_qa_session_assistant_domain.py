"""Store the assistant domain used for each QA answer.

Revision ID: 053_qa_session_assistant_domain
Revises: 052_knowledge_domain
Create Date: 2026-11-18
"""

import sqlalchemy as sa
from alembic import op

revision = "053_qa_session_assistant_domain"
down_revision = "052_knowledge_domain"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "qa_sessions", sa.Column("assistant_domain", sa.String(length=20), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("qa_sessions", "assistant_domain")
