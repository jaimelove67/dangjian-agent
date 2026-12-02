"""签到记录关联应到名单成员（知道"这是谁"）。

Revision ID: 055_signin_participant
Revises: 054_meeting_signin
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op

revision = "055_signin_participant"
down_revision = "054_meeting_signin"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "meeting_signins",
        sa.Column("participant_id", sa.String(length=100), nullable=False, server_default=""),
    )
    op.create_index(
        "ix_signin_participant", "meeting_signins", ["meeting_id", "participant_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_signin_participant", table_name="meeting_signins")
    op.drop_column("meeting_signins", "participant_id")
