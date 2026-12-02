"""Add business domain tags to knowledge documents.

Revision ID: 052_knowledge_domain
Revises: 051_internal_notifications
Create Date: 2026-11-18
"""

import sqlalchemy as sa
from alembic import op

revision = "052_knowledge_domain"
down_revision = "051_internal_notifications"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "knowledge_docs",
        sa.Column(
            "domain",
            sa.String(length=20),
            nullable=False,
            server_default="policy",
        ),
    )
    op.create_index(
        "ix_knowledge_docs_domain", "knowledge_docs", ["domain"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_knowledge_docs_domain", table_name="knowledge_docs")
    op.drop_column("knowledge_docs", "domain")
