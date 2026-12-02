"""签到记录绑定登录账号：身份由登录令牌决定，不再采信前端传的姓名。

Revision ID: 056
Revises: 055
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "056_signin_user"
down_revision = "055_signin_participant"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "meeting_signins",
        sa.Column("user_id", sa.String(length=36), nullable=False, server_default=""),
    )
    op.create_index(
        "ix_signin_user", "meeting_signins", ["meeting_id", "user_id"], unique=False
    )
    # 历史记录没有 user_id，按姓名回填到唯一同名的档案账号上；重名一律留空，
    # 宁可让支书手工核对，也不猜。
    op.execute(
        """
        UPDATE meeting_signins s
        SET user_id = p.user_id
        FROM member_profiles p
        WHERE s.user_id = ''
          AND s.is_deleted = false
          AND p.is_deleted = false
          AND p.user_id IS NOT NULL
          AND p.name = s.name
          AND (SELECT count(*) FROM member_profiles q
               WHERE q.tenant_id = p.tenant_id AND q.is_deleted = false
                 AND q.name = p.name) = 1
        """
    )


def downgrade() -> None:
    op.drop_index("ix_signin_user", table_name="meeting_signins")
    op.drop_column("meeting_signins", "user_id")
