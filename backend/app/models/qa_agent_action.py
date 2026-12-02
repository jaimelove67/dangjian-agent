"""智能体待确认操作：写操作先登记，人工确认后才执行。"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class QaAgentAction(Base):
    """一次待确认的智能体写操作；只有 pending 状态可被确认或取消。"""

    __tablename__ = "qa_agent_actions"
    __table_args__ = (
        Index("ix_qa_agent_actions_owner", "tenant_id", "user_id", "status"),
        Index("ix_qa_agent_actions_expires", "tenant_id", "status", "expires_at"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_qa_agent_actions_idempotency"),
    )

    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tool_name: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    args: Mapped[Any] = mapped_column(JSON, nullable=False, default=dict)
    #: 用户确认时提交的最终参数；未修改时为原参数副本。
    confirmed_args: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    result: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
