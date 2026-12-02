"""出勤人工裁定表：迟到、请假、补签、缺席与扫码事实分表存放。

Revision ID: 057
Revises: 056
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "057_attendance_marks"
down_revision = "056_signin_user"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "meeting_attendance_marks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("meeting_id", sa.String(length=36), nullable=False),
        sa.Column("participant_id", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False, server_default=""),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("marked_by", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("marked_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "meeting_id", "participant_id", name="uq_attendance_mark"
        ),
    )
    op.create_index(
        "ix_meeting_attendance_marks_tenant_id",
        "meeting_attendance_marks",
        ["tenant_id"],
    )
    op.create_index(
        "ix_meeting_attendance_marks_meeting_id",
        "meeting_attendance_marks",
        ["meeting_id"],
    )
    op.create_index(
        "ix_attendance_mark_meeting",
        "meeting_attendance_marks",
        ["meeting_id", "kind"],
    )


def downgrade() -> None:
    op.drop_index("ix_attendance_mark_meeting", table_name="meeting_attendance_marks")
    op.drop_index(
        "ix_meeting_attendance_marks_meeting_id", table_name="meeting_attendance_marks"
    )
    op.drop_index(
        "ix_meeting_attendance_marks_tenant_id", table_name="meeting_attendance_marks"
    )
    op.drop_table("meeting_attendance_marks")
