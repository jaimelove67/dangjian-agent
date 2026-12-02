"""长期问答记录，与 Redis 中有期限的多轮上下文分别保存。"""

from typing import Any

from sqlalchemy import JSON, Boolean, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.schemas.qa import DEFAULT_DISCLAIMER


class QASession(Base):
    __tablename__ = "qa_sessions"
    __table_args__ = (Index("ix_qa_sessions_user_created", "tenant_id", "user_id", "created_at"),)

    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[Any] = mapped_column(JSON, nullable=False, default=list)
    data_level: Mapped[str] = mapped_column(String(20), nullable=False, default="public")
    has_sufficient_evidence: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retrieved_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warnings: Mapped[Any] = mapped_column(JSON, nullable=False, default=list)
    disclaimer: Mapped[str] = mapped_column(Text, nullable=False, default=DEFAULT_DISCLAIMER)
    refused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: 本次提问携带的附件元数据（编号 / 文件名 / 字数 / 是否截断）。
    #: 只存元数据不存正文：材料是提问人的临时背景，长期留存正文既无必要也扩大泄露面。
    attachments: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    #: 本次回答参考的本人资料来源（档案 / 采集表 / 个人材料）元数据；
    # 只存名称和编号，不存个人材料正文。
    personal_sources: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    #: 本次回答使用的角色与权限范围快照（角色、业务范围、知识库范围）；
    # 只存标签，不存账号姓名、组织名称或个人材料正文。
    access_context: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    #: 本次回答生成的待确认操作编号；历史回看时按编号读取当前状态。
    agent_action_ids: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    #: 本次回答使用的领域助手，用于历史回看；空表示未启用或平台管理员。
    assistant_domain: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # 版本指纹（SEC-11 / T-SEC-11）：这条答案由哪个提示词版本、哪个工作流契约版本产出。
    # 允许为空：本功能上线前的历史记录没有留痕，界面显示"未留痕"而不是假装知道。
    versions: Mapped[Any | None] = mapped_column(JSON, nullable=True)
