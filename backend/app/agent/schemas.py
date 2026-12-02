"""智能体工具契约：工具定义、执行上下文与结果。

工具只负责读取本系统已授权的数据或生成待确认草稿；权限与租户范围由
执行器在服务端校验，模型输出不作为授权依据。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.domains import Domain
from app.core.security import Permission
from app.models.user import User, UserRole


@dataclass
class AgentContext:
    """一次工具调用可用的服务端上下文。"""

    db: AsyncSession
    user: User
    tenant_id: str
    request_id: str = ""
    session_id: str | None = None


@dataclass
class ToolOutput:
    """工具执行结果；text 会作为“系统实时数据”进入回答提示词。"""

    summary: str
    text: str
    data: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    record_count: int = 0


# 各工具的参数模型不同，执行器已先按 args_model 校验，这里保持宽松签名。
ToolHandler = Callable[[AgentContext, Any], Awaitable[ToolOutput]]
# 写操作在生成待确认卡片前补充服务端可解析的信息（如按标题匹配课程/活动）。
ToolPreparer = Callable[[AgentContext, Any], Awaitable[Any]]


@dataclass(frozen=True)
class ToolSpec:
    """工具注册信息；permission 为空表示登录即可使用。"""

    name: str
    title: str
    description: str
    args_model: type[BaseModel]
    handler: ToolHandler
    domain: Domain
    permission: Permission | None = None
    #: 写操作只生成待确认记录，确认后才调用 handler。
    requires_confirmation: bool = False
    #: 进一步限制可用角色；None 表示只按 permission 判断。
    roles: frozenset[UserRole] | None = None
    #: 用户确认前允许修改的参数名；未列出的字段只能沿用模型建议。
    editable_fields: frozenset[str] = frozenset()
    #: 生成待确认操作前的只读解析步骤，用于把标题解析成明确的业务编号。
    prepare: ToolPreparer | None = None


@dataclass
class ToolPlan:
    """模型给出的工具选择；参数在使用前必须再次校验。"""

    name: str
    args: dict[str, Any] = field(default_factory=dict)
    domain: str = ""
    confidence: float = 1.0
    clarify: str = ""


@dataclass
class ClarificationInfo:
    """低置信度时向用户展示的方向选项。"""

    question: str
    original_question: str
    options: list[dict[str, str]] = field(default_factory=list)


@dataclass
class PendingActionInfo:
    """待确认操作对外展示所需的最小信息。"""

    id: str
    tool: str
    title: str
    summary: str
    status: str
    expires_at: datetime
    fields: list[dict[str, str]] = field(default_factory=list)
    editable: list[str] = field(default_factory=list)


@dataclass
class ToolTrace:
    """对外展示与审计用的工具调用记录。"""

    name: str
    title: str
    status: str
    summary: str = ""
    duration_ms: int = 0
    record_count: int = 0
    action_id: str = ""
    domain: str = ""
