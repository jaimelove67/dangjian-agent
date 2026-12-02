"""智能体工具注册表。

模型只能看到当前账号有权限的工具；执行前执行器会再次校验权限，
避免会话期间角色调整后仍按旧目录调用。
"""

from __future__ import annotations

from typing import Any

from app.agent.schemas import ToolSpec
from app.agent.tools import TOOL_SPECS
from app.core.domains import Domain
from app.core.security import has_permission
from app.models.user import User, UserRole

_SPECS: dict[str, ToolSpec] = {spec.name: spec for spec in TOOL_SPECS}


def available_tools(user: User, domain: Domain | None = None) -> list[ToolSpec]:
    """按当前账号角色返回可用工具；平台管理员不读取学校业务数据。"""
    role = user.role or UserRole.MEMBER
    if role == UserRole.SYSTEM_ADMIN:
        return []
    return [
        spec
        for spec in _SPECS.values()
        if (spec.permission is None or has_permission(role, spec.permission))
        and (spec.roles is None or role in spec.roles)
        and (domain is None or spec.domain == domain)
    ]


def get_tool(name: str) -> ToolSpec | None:
    """按名称取工具；未知名称一律视为不可用。"""
    return _SPECS.get(name)


def catalog_text(specs: list[ToolSpec]) -> str:
    """把工具目录渲染进调度提示词；不含任何未授权工具。"""
    lines = []
    for spec in specs:
        fields: dict[str, Any] = getattr(spec.args_model, "model_json_schema", lambda: {})()
        properties = fields.get("properties") or {}
        if properties:
            args = "参数：" + "、".join(
                f"{key}（{value.get('description') or '可选'}）"
                for key, value in properties.items()
            )
        else:
            args = "不需要参数"
        lines.append(f"- {spec.name}｜{spec.title}｜{args}｜{spec.description}")
    return "\n".join(lines)
