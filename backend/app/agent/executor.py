"""工具执行器：权限二次校验、参数校验、计时与失败降级。"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass

from fastapi import HTTPException
from pydantic import ValidationError

from app.agent.actions import create_pending_action, pending_info
from app.agent.planner import plan_tool
from app.agent.registry import available_tools
from app.agent.schemas import (
    AgentContext,
    ClarificationInfo,
    PendingActionInfo,
    ToolOutput,
    ToolPlan,
    ToolSpec,
    ToolTrace,
)
from app.core.config import settings
from app.core.domains import DOMAIN_HINTS, DOMAIN_LABELS, Domain
from app.core.rate_limit import acquire
from app.core.security import has_permission
from app.llm.base import DataLevel
from app.models.user import UserRole

logger = logging.getLogger(__name__)


@dataclass
class AgentRun:
    """一次智能体执行结果；没有工具时字段都为空。"""

    trace: ToolTrace | None = None
    output: ToolOutput | None = None
    pending: PendingActionInfo | None = None
    clarification: ClarificationInfo | None = None
    domain: str = ""


async def _allow_plan(ctx: AgentContext) -> bool:
    """每账号的规划调用限额；超限时本次跳过工具，不影响普通问答。"""
    identity = hashlib.sha256(f"{ctx.tenant_id}:{ctx.user.id}".encode()).hexdigest()
    try:
        await acquire("agent_plan", identity, settings.AGENT_PLAN_RATE_LIMIT_PER_MINUTE)
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        logger.warning(
            "agent_plan_rate_limited",
            extra={"tenant_id": ctx.tenant_id, "request_id": ctx.request_id},
        )
        return False
    return True


def _clarification(tools: list[ToolSpec], plan: ToolPlan, question: str) -> ClarificationInfo:
    available = {spec.domain for spec in tools} | {Domain.POLICY}
    suggested: Domain | None = None
    for value in (plan.clarify, plan.domain):
        if not value:
            continue
        try:
            candidate = Domain(value)
        except ValueError:
            continue
        if candidate in available:
            suggested = candidate
            break
    ordered: list[Domain] = []
    if suggested in available:
        ordered.append(suggested)
    ordered.extend(domain for domain in Domain if domain in available and domain not in ordered)
    return ClarificationInfo(
        question="请选择你想办理的方向，我会按所选模块继续。",
        original_question=question,
        options=[
            {
                "domain": domain.value,
                "label": DOMAIN_LABELS[domain],
                "description": DOMAIN_HINTS[domain],
            }
            for domain in ordered
        ],
    )


async def run_agent(
    *,
    question: str,
    ctx: AgentContext,
    data_level: DataLevel,
    domain: str | None = None,
) -> AgentRun:
    """选择并执行一个只读或待确认工具；任何异常都降级为空结果。"""
    selected: Domain | None = None
    if domain:
        try:
            selected = Domain(domain)
        except ValueError:
            selected = None
    tools = available_tools(ctx.user, selected)
    if not tools:
        return AgentRun(domain=domain or "")
    if not await _allow_plan(ctx):
        return AgentRun(domain=domain or "")
    plan = await plan_tool(
        question,
        tools,
        data_level=data_level,
        context={
            "tenant_id": ctx.tenant_id,
            "user_id": str(ctx.user.id),
            "request_id": ctx.request_id,
        },
    )
    if plan is None:
        return AgentRun(domain=domain or "")
    if not plan.name:
        if plan.confidence < settings.AGENT_CLARIFY_THRESHOLD:
            return AgentRun(
                domain=plan.domain,
                clarification=_clarification(tools, plan, question),
            )
        return AgentRun(domain=plan.domain)

    spec = next((item for item in tools if item.name == plan.name), None)
    if spec is None:
        return AgentRun(domain=plan.domain)

    role = ctx.user.role or UserRole.MEMBER
    if spec.permission is not None and not has_permission(role, spec.permission):
        # 理论上模型看不到未授权工具，这里仍按 fail-closed 处理。
        logger.warning(
            "agent_tool_permission_denied",
            extra={"tool": spec.name, "role": role.value, "request_id": ctx.request_id},
        )
        return AgentRun(
            trace=ToolTrace(
                name=spec.name,
                title=spec.title,
                domain=spec.domain.value,
                status="rejected",
                summary="当前账号无权读取该数据",
            )
        )
    if spec.roles is not None and role not in spec.roles:
        logger.warning(
            "agent_tool_role_denied",
            extra={"tool": spec.name, "role": role.value, "request_id": ctx.request_id},
        )
        return AgentRun(
            trace=ToolTrace(
                name=spec.name,
                title=spec.title,
                domain=spec.domain.value,
                status="rejected",
                summary="当前角色不能办理该事项",
            )
        )

    try:
        args = spec.args_model.model_validate(plan.args)
    except ValidationError:
        return AgentRun(
            trace=ToolTrace(
                name=spec.name,
                title=spec.title,
                domain=spec.domain.value,
                status="failed",
                summary="工具参数不完整，已跳过本次数据读取",
            )
        )

    if spec.requires_confirmation:
        if spec.prepare is not None:
            try:
                args = await spec.prepare(ctx, args)
            except HTTPException as exc:
                return AgentRun(
                    trace=ToolTrace(
                        name=spec.name,
                        title=spec.title,
                        domain=spec.domain.value,
                        status="failed",
                        summary=str(exc.detail),
                    )
                )
            except Exception:  # noqa: BLE001 - 解析失败不能拖垮问答
                logger.exception(
                    "agent_tool_prepare_failed",
                    extra={"tool": spec.name, "request_id": ctx.request_id},
                )
                return AgentRun(
                    trace=ToolTrace(
                        name=spec.name,
                        title=spec.title,
                        domain=spec.domain.value,
                        status="failed",
                        summary="未能确认具体课程或活动，请补充更完整的名称",
                    )
                )
        try:
            action = await create_pending_action(ctx, spec, args)
        except Exception:  # noqa: BLE001 - 登记失败不能拖垮问答
            logger.exception(
                "agent_action_create_failed",
                extra={"tool": spec.name, "request_id": ctx.request_id},
            )
            return AgentRun(
                trace=ToolTrace(
                    name=spec.name,
                    title=spec.title,
                    domain=spec.domain.value,
                    status="failed",
                    summary="待确认操作登记失败，请稍后重试",
                )
            )
        return AgentRun(
            trace=ToolTrace(
                name=spec.name,
                title=spec.title,
                domain=spec.domain.value,
                status="pending",
                summary="已生成待确认操作",
                action_id=str(action.id),
            ),
            pending=pending_info(action),
        )

    started = time.perf_counter()
    try:
        output = await spec.handler(ctx, args)
    except Exception:  # noqa: BLE001 - 工具失败不能拖垮问答
        logger.exception(
            "agent_tool_failed",
            extra={"tool": spec.name, "request_id": ctx.request_id},
        )
        return AgentRun(
            trace=ToolTrace(
                name=spec.name,
                title=spec.title,
                domain=spec.domain.value,
                status="failed",
                summary="系统数据读取失败，本次仅按制度库与已提供材料回答",
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        )

    duration_ms = int((time.perf_counter() - started) * 1000)
    return AgentRun(
        trace=ToolTrace(
            name=spec.name,
            title=spec.title,
            status="executed",
            summary=output.summary,
            duration_ms=duration_ms,
            record_count=output.record_count,
        ),
        output=output,
    )
