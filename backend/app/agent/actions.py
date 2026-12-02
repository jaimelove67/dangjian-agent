"""待确认操作的创建、确认与取消。

所有写操作都先登记为 pending，只有当前账号确认后才执行；
租户、账号与状态在每次读取时重新校验。
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.registry import available_tools, get_tool
from app.agent.schemas import AgentContext, PendingActionInfo, ToolOutput, ToolSpec
from app.core.metrics import observe_agent_action
from app.core.tenant import bypass_tenant_filter
from app.models.qa_agent_action import QaAgentAction
from app.models.user import User
from app.services.activity_service import ACTIVITY_TYPES

logger = logging.getLogger(__name__)

ACTION_TTL_MINUTES = 10
FIELD_LABELS: dict[str, dict[str, str]] = {
    "create_meeting_draft": {
        "activity_type": "会议类型",
        "title": "会议标题",
        "scheduled_on": "计划日期",
        "host": "主持人",
        "location": "地点",
        "meeting_time": "时间",
        "agenda": "议程",
        "notice": "通知",
    },
    "create_notice_draft": {
        "category": "信息类型",
        "title": "标题",
        "content": "正文",
        "starts_on": "开始日期",
        "expires_on": "截止日期",
    },
    "enroll_my_event": {
        "title": "活动",
        "starts_at": "活动时间",
        "location": "地点",
    },
    "save_my_note": {
        "title": "课程",
        "material_id": "资料分区",
        "note": "笔记内容",
    },
    "send_internal_reminder": {
        "title": "提醒标题",
        "content": "提醒内容",
        "category": "提醒类别",
        "audience_name": "接收组织",
    },
}
CATEGORY_LABELS = {"notice": "通知公告", "publicity": "公示事项"}
MATERIAL_LABELS = {"reading": "课程资料", "lesson": "课程视频"}
REMINDER_CATEGORY_LABELS = {
    "reminder": "工作提醒",
    "study": "学习提醒",
    "meeting": "会议提醒",
    "material": "材料提醒",
    "other": "其他",
}


def utc_now() -> datetime:
    """与库内时间列一致：UTC 朴素时间。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _display(value: Any) -> str:
    if isinstance(value, str) and value in ACTIVITY_TYPES:
        text = ACTIVITY_TYPES[value]
    elif isinstance(value, str) and value in CATEGORY_LABELS:
        text = CATEGORY_LABELS[value]
    elif isinstance(value, str) and value in MATERIAL_LABELS:
        text = MATERIAL_LABELS[value]
    elif isinstance(value, str) and value in REMINDER_CATEGORY_LABELS:
        text = REMINDER_CATEGORY_LABELS[value]
    else:
        text = str(value)
    # 卡片只做预览；正文过长时截断，完整内容在业务页面查看。
    return text if len(text) <= 400 else text[:400] + "…"


def action_fields(action: QaAgentAction) -> list[dict[str, str]]:
    labels = FIELD_LABELS.get(action.tool_name, {})
    spec = get_tool(action.tool_name)
    editable = spec.editable_fields if spec else frozenset()
    values = (action.confirmed_args if action.confirmed_args is not None else action.args) or {}
    keys = list(values.keys()) + [key for key in labels if key in editable and key not in values]
    fields = []
    for key in keys:
        if key not in labels and key not in editable:
            continue
        value = values.get(key)
        if (value is None or value == "") and key not in editable:
            continue
        fields.append(
            {
                "key": str(key),
                "label": labels.get(key, str(key)),
                "value": _display(value) if value not in (None, "") else "",
                "raw": "" if value is None else str(value),
            }
        )
    return fields


def changed_fields(action: QaAgentAction) -> list[str]:
    """原建议与确认值的差异字段，用于审计，不记录正文。"""
    original = action.args or {}
    final = action.confirmed_args or {}
    return sorted(key for key in set(original) | set(final) if original.get(key) != final.get(key))


def pending_info(action: QaAgentAction) -> PendingActionInfo:
    spec = get_tool(action.tool_name)
    status = action.status
    if status == "pending" and action.expires_at < utc_now():
        # 后台清理前先按过期展示，避免历史记录长期显示“待确认”。
        action.status = "expired"
        status = "expired"
    return PendingActionInfo(
        id=str(action.id),
        tool=action.tool_name,
        title=action.title,
        summary=action.summary,
        status=status,
        expires_at=action.expires_at,
        fields=action_fields(action),
        editable=sorted(spec.editable_fields) if spec else [],
    )


async def create_pending_action(ctx: AgentContext, spec: ToolSpec, args: Any) -> QaAgentAction:
    """登记一条待确认操作；不调用工具处理器。"""
    action = QaAgentAction(
        tenant_id=ctx.tenant_id,
        user_id=str(ctx.user.id),
        session_id=ctx.session_id,
        tool_name=spec.name,
        title=spec.title,
        summary=spec.description,
        args=args.model_dump(mode="json"),
        status="pending",
        idempotency_key=uuid.uuid4().hex,
        request_id=ctx.request_id,
        expires_at=utc_now() + timedelta(minutes=ACTION_TTL_MINUTES),
    )
    ctx.db.add(action)
    await ctx.db.flush()
    observe_agent_action(spec.name, "proposed")
    return action


async def load_action(db: AsyncSession, user: User, action_id: str) -> QaAgentAction:
    """按租户与账号读取待确认操作；读取时顺带标记已过期的记录。"""
    action = (
        await db.execute(
            select(QaAgentAction).where(
                QaAgentAction.id == action_id,
                QaAgentAction.tenant_id == str(user.tenant_id),
                QaAgentAction.user_id == str(user.id),
                QaAgentAction.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if action is None:
        raise HTTPException(404, "待确认操作不存在，请重新提问")
    if action.status == "pending" and action.expires_at < utc_now():
        action.status = "expired"
        await db.flush()
    return action


async def expire_pending_actions(db: AsyncSession) -> int:
    """把超过有效期的待确认操作统一标记为 expired，供后台定时任务调用。"""
    with bypass_tenant_filter():
        result = await db.execute(
            update(QaAgentAction)
            .where(
                QaAgentAction.status == "pending",
                QaAgentAction.expires_at < utc_now(),
                QaAgentAction.is_deleted.is_(False),
            )
            .values(status="expired", updated_at=utc_now())
        )
    await db.commit()
    return int(result.rowcount or 0)


def _ensure_pending(action: QaAgentAction) -> None:
    if action.status == "executed":
        raise HTTPException(409, "该操作已办理，请勿重复提交")
    if action.status == "rejected":
        raise HTTPException(409, "该操作已取消")
    if action.status == "expired" or action.expires_at < utc_now():
        action.status = "expired"
        raise HTTPException(409, "待确认操作已过期，请重新提问")
    if action.status != "pending":
        raise HTTPException(409, "当前操作状态不允许继续办理")


async def confirm_action(
    db: AsyncSession,
    user: User,
    action_id: str,
    *,
    request_id: str = "",
    overrides: dict[str, Any] | None = None,
) -> tuple[QaAgentAction, ToolOutput]:
    """执行已确认的写操作；权限与角色在确认时再次校验。

    ``overrides`` 只允许覆盖工具声明的 ``editable_fields``；
    原始建议与最终确认值分别保存在 args / confirmed_args。
    """
    action = await load_action(db, user, action_id)
    _ensure_pending(action)

    spec = get_tool(action.tool_name)
    available = {item.name for item in available_tools(user)}
    if spec is None or spec.name not in available or not spec.requires_confirmation:
        raise HTTPException(403, "当前账号无权办理该操作")

    original = dict(action.args or {})
    edits = dict(overrides or {})
    unknown = sorted(set(edits) - spec.editable_fields)
    if unknown:
        raise HTTPException(400, "以下字段不可修改：" + "、".join(unknown))
    final_args = {**original, **edits}

    try:
        args = spec.args_model.model_validate(final_args)
    except ValidationError as exc:
        # 编辑内容不完整时保留 pending，用户可以继续修改后重试。
        raise HTTPException(422, "填写内容不完整，请检查后重试") from exc

    action.confirmed_args = final_args
    if final_args != original:
        action.edited_at = utc_now()

    ctx = AgentContext(
        db=db,
        user=user,
        tenant_id=str(user.tenant_id),
        request_id=request_id,
        session_id=action.session_id,
    )
    action.confirmed_at = utc_now()
    try:
        output = await spec.handler(ctx, args)
    except Exception as exc:  # noqa: BLE001 - 失败必须落库并如实返回
        action.status = "failed"
        action.error = str(exc)[:1000]
        action.executed_at = utc_now()
        logger.exception(
            "agent_action_failed",
            extra={"action_id": str(action.id), "tool": spec.name},
        )
        detail = exc.detail if isinstance(exc, HTTPException) else "办理失败，请稍后重试"
        raise HTTPException(409, f"操作未完成：{detail}") from exc

    action.status = "executed"
    action.result = output.data
    action.executed_at = utc_now()
    if action.edited_at is not None:
        observe_agent_action(spec.name, "edited")
    observe_agent_action(spec.name, "confirmed")
    return action, output


async def cancel_action(db: AsyncSession, user: User, action_id: str) -> QaAgentAction:
    """取消待确认操作；已执行的操作不能被取消。"""
    action = await load_action(db, user, action_id)
    if action.status == "executed":
        raise HTTPException(409, "该操作已办理，不能取消")
    if action.status == "rejected":
        return action
    if action.status == "pending" and action.expires_at >= utc_now():
        action.status = "rejected"
        action.confirmed_at = utc_now()
        observe_agent_action(action.tool_name, "cancelled")
    return action
