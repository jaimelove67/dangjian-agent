"""站内提醒：组织或个人定向通知，与外部渠道投递台账分开。"""

from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class InternalNotification(Base):
    """一条站内提醒；受众为组织或单个账号，二者必居其一。"""

    __tablename__ = "internal_notifications"
    __table_args__ = (
        Index("ix_internal_notifications_created", "tenant_id", "created_at"),
        Index("ix_internal_notifications_org", "tenant_id", "org_unit_id", "status"),
        Index("ix_internal_notifications_recipient", "tenant_id", "recipient_id"),
    )

    sender_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    sender_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    org_unit_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    recipient_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(30), nullable=False, default="reminder")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="sent")
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    withdrawn_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class InternalNotificationRead(Base):
    """当前账号的已读时间；同一提醒每账号只有一条记录。"""

    __tablename__ = "internal_notification_reads"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "notification_id", "user_id", name="uq_internal_notification_read"
        ),
        Index("ix_internal_notification_reads_user", "tenant_id", "user_id", "read_at"),
    )

    notification_id: Mapped[str] = mapped_column(String(36), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    read_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
