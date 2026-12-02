"""智能体工具注册表与调度解析的纯逻辑测试（不依赖数据库）。"""

from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError

from app.agent import executor
from app.agent.actions import (
    action_fields,
    cancel_action,
    changed_fields,
    confirm_action,
    expire_pending_actions,
    load_action,
    pending_info,
    utc_now,
)
from app.core.domains import Domain
from app.agent.planner import parse_plan, parse_plan_meta
from app.agent.registry import available_tools, catalog_text
from app.agent.schemas import AgentContext, ToolOutput, ToolPlan, ToolSpec
from app.agent.tools import (
    CreateMeetingDraftArgs,
    CreateNoticeDraftArgs,
    EnrollEventArgs,
    MeetingStatusArgs,
    MyTasksArgs,
    SaveNoteArgs,
    SendReminderArgs,
    _unique_match,
)
from app.core.security import Permission
from app.llm.base import DataLevel
from app.models.qa_agent_action import QaAgentAction
from app.models.user import UserRole


def user(role: UserRole) -> SimpleNamespace:
    return SimpleNamespace(id="u1", role=role, tenant_id="t1", org_unit_id="branch-1")


def test_member_only_gets_self_service_tool() -> None:
    names = {spec.name for spec in available_tools(user(UserRole.MEMBER))}
    assert {"my_tasks", "enroll_my_event", "save_my_note"} <= names


def test_applicant_only_gets_self_service_tool() -> None:
    names = {spec.name for spec in available_tools(user(UserRole.APPLICANT))}
    assert {"my_tasks", "enroll_my_event", "save_my_note"} <= names


def test_branch_secretary_gets_scoped_read_tools() -> None:
    names = {spec.name for spec in available_tools(user(UserRole.BRANCH_SECRETARY))}
    assert {"my_tasks", "org_progress", "meeting_status"} <= names


def test_platform_admin_gets_no_school_tools() -> None:
    assert available_tools(user(UserRole.SYSTEM_ADMIN)) == []


def test_only_branch_roles_get_meeting_draft_tool() -> None:
    assert "create_meeting_draft" in {
        spec.name for spec in available_tools(user(UserRole.BRANCH_SECRETARY))
    }
    assert "create_meeting_draft" in {
        spec.name for spec in available_tools(user(UserRole.ORGANIZER))
    }
    assert "create_meeting_draft" not in {
        spec.name for spec in available_tools(user(UserRole.SCHOOL_ADMIN))
    }
    assert "create_meeting_draft" not in {
        spec.name for spec in available_tools(user(UserRole.DEPARTMENT_ADMIN))
    }


def test_only_school_admin_gets_notice_draft_tool() -> None:
    assert "create_notice_draft" in {
        spec.name for spec in available_tools(user(UserRole.SCHOOL_ADMIN))
    }
    assert "create_notice_draft" not in {
        spec.name for spec in available_tools(user(UserRole.BRANCH_SECRETARY))
    }
    assert "create_notice_draft" not in {
        spec.name for spec in available_tools(user(UserRole.DEPARTMENT_ADMIN))
    }


def test_only_management_roles_can_send_internal_reminders() -> None:
    for role in (
        UserRole.SCHOOL_ADMIN,
        UserRole.DEPARTMENT_ADMIN,
        UserRole.BRANCH_SECRETARY,
        UserRole.ORGANIZER,
    ):
        assert "send_internal_reminder" in {spec.name for spec in available_tools(user(role))}
    for role in (UserRole.MEMBER, UserRole.APPLICANT, UserRole.SYSTEM_ADMIN):
        assert "send_internal_reminder" not in {spec.name for spec in available_tools(user(role))}


def test_catalog_contains_only_given_tools() -> None:
    text = catalog_text(available_tools(user(UserRole.MEMBER)))
    assert "my_tasks" in text
    assert "org_progress" not in text
    assert "meeting_status" not in text


def test_parse_plan_accepts_plain_json() -> None:
    plan = parse_plan('{"tool": "org_progress", "args": {}}', {"org_progress"})
    assert plan is not None
    assert plan.name == "org_progress"
    assert plan.args == {}


def test_parse_plan_accepts_fenced_json() -> None:
    plan = parse_plan(
        '```json\n{"tool": "meeting_status", "args": {"days": 60}}\n```',
        {"meeting_status"},
    )
    assert plan is not None
    assert plan.args == {"days": 60}


def test_parse_plan_rejects_unknown_or_null_tool() -> None:
    assert parse_plan('{"tool": "delete_member"}', {"org_progress"}) is None
    assert parse_plan('{"tool": null}', {"org_progress"}) is None
    assert parse_plan("没有工具可以回答", {"org_progress"}) is None


def test_parse_plan_rejects_non_object_args() -> None:
    assert parse_plan('{"tool": "my_tasks", "args": [1, 2]}', {"my_tasks"}) is None


def test_parse_plan_uses_registry_domain() -> None:
    plan = parse_plan(
        '{"domain": "learning", "tool": "my_tasks"}',
        {"my_tasks": "organization"},
    )
    assert plan is not None
    assert plan.domain == "organization"


def test_parse_plan_defaults_domain_for_set_input() -> None:
    plan = parse_plan('{"tool": "my_tasks"}', {"my_tasks"})
    assert plan is not None
    assert plan.domain == "policy"


def test_parse_plan_meta_keeps_confidence_and_clarify() -> None:
    plan = parse_plan_meta(
        '{"domain": "organization", "tool": null, "confidence": 0.2, ' '"clarify": "organization"}',
        {"my_tasks": "organization"},
    )
    assert plan is not None
    assert plan.name == ""
    assert plan.confidence == 0.2
    assert plan.clarify == "organization"


def test_available_tools_can_be_filtered_by_domain() -> None:
    learning = {spec.name for spec in available_tools(user(UserRole.MEMBER), Domain.LEARNING)}
    organization = {
        spec.name for spec in available_tools(user(UserRole.MEMBER), Domain.ORGANIZATION)
    }
    assert learning == {"enroll_my_event", "save_my_note"}
    assert organization == {"my_tasks"}


def test_tool_arguments_are_bounded() -> None:
    with pytest.raises(ValidationError):
        MeetingStatusArgs(days=1)
    with pytest.raises(ValidationError):
        MeetingStatusArgs(days=999)
    with pytest.raises(ValidationError):
        MyTasksArgs(limit=0)
    assert MyTasksArgs(limit=3).limit == 3


class _EmptyArgs(BaseModel):
    pass


async def _fake_handler(_ctx: AgentContext, _args: _EmptyArgs) -> ToolOutput:
    return ToolOutput(summary="已读取测试数据", text="测试数据", record_count=2)


def _fake_spec(permission: Permission | None) -> ToolSpec:
    return ToolSpec(
        name="fake_tool",
        title="测试工具",
        description="仅用于测试",
        args_model=_EmptyArgs,
        handler=_fake_handler,
        domain=Domain.ORGANIZATION,
        permission=permission,
    )


async def test_executor_executes_permitted_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = _fake_spec(None)
    monkeypatch.setattr(executor, "available_tools", lambda _user, _domain=None: [spec])

    async def fake_plan(*_args, **_kwargs):
        return ToolPlan(name="fake_tool")

    monkeypatch.setattr(executor, "plan_tool", fake_plan)
    ctx = AgentContext(db=None, user=user(UserRole.MEMBER), tenant_id="t1")
    run = await executor.run_agent(
        question="测试",
        ctx=ctx,
        data_level=DataLevel.PUBLIC,
    )
    assert run.trace is not None
    assert run.trace.status == "executed"
    assert run.trace.record_count == 2
    assert run.output is not None
    assert run.output.text == "测试数据"


async def test_executor_fails_closed_when_permission_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec = _fake_spec(Permission.MATERIAL_REVIEW)
    monkeypatch.setattr(executor, "available_tools", lambda _user, _domain=None: [spec])

    async def fake_plan(*_args, **_kwargs):
        return ToolPlan(name="fake_tool")

    monkeypatch.setattr(executor, "plan_tool", fake_plan)
    ctx = AgentContext(db=None, user=user(UserRole.MEMBER), tenant_id="t1")
    run = await executor.run_agent(
        question="测试",
        ctx=ctx,
        data_level=DataLevel.PUBLIC,
    )
    assert run.trace is not None
    assert run.trace.status == "rejected"
    assert run.output is None


async def test_executor_degrades_when_planner_returns_unknown_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(executor, "available_tools", lambda _user, _domain=None: [_fake_spec(None)])

    async def fake_plan(*_args, **_kwargs):
        return ToolPlan(name="unknown_tool")

    monkeypatch.setattr(executor, "plan_tool", fake_plan)
    ctx = AgentContext(db=None, user=user(UserRole.MEMBER), tenant_id="t1")
    run = await executor.run_agent(
        question="测试",
        ctx=ctx,
        data_level=DataLevel.PUBLIC,
    )
    assert run.trace is None
    assert run.output is None


def test_meeting_draft_requires_title_and_date() -> None:
    with pytest.raises(ValidationError):
        CreateMeetingDraftArgs(activity_type="party_lecture")
    args = CreateMeetingDraftArgs(title="专题党课", scheduled_on="2026-12-01")
    assert args.activity_type == "branch_member_meeting"


def test_meeting_draft_accepts_chinese_activity_type() -> None:
    args = CreateMeetingDraftArgs(activity_type="党课", title="专题党课", scheduled_on="2026-12-01")
    assert args.activity_type == "party_lecture"


class _FakeResult:
    def __init__(self, value: QaAgentAction) -> None:
        self._value = value

    def scalar_one_or_none(self) -> QaAgentAction:
        return self._value


class _FakeDB:
    def __init__(self, action: QaAgentAction) -> None:
        self.action = action

    async def execute(self, _statement: Any) -> _FakeResult:
        return _FakeResult(self.action)

    async def flush(self) -> None:
        return None


def action(
    *,
    tool_name: str = "create_meeting_draft",
    status: str = "pending",
    expires_minutes: int = 5,
    args: dict[str, Any] | None = None,
) -> QaAgentAction:
    item = QaAgentAction()
    item.id = "a1"
    item.tenant_id = "t1"
    item.user_id = "u1"
    item.tool_name = tool_name
    item.title = "生成会议草稿"
    item.summary = "只生成草稿"
    item.args = args or {"activity_type": "party_lecture", "title": "专题党课"}
    item.status = status
    item.is_deleted = False
    item.expires_at = utc_now() + timedelta(minutes=expires_minutes)
    return item


def test_pending_action_fields_are_human_readable() -> None:
    fields = action_fields(action())
    labels = {field["label"]: field["value"] for field in fields}
    assert labels["会议类型"] == "党课"
    assert labels["会议标题"] == "专题党课"
    raw = {field["key"]: field["raw"] for field in fields}
    assert raw["activity_type"] == "party_lecture"
    assert "title" in pending_info(action()).editable


async def test_cancel_pending_action() -> None:
    item = action()
    await cancel_action(_FakeDB(item), user(UserRole.BRANCH_SECRETARY), "a1")
    assert item.status == "rejected"


async def test_executed_action_cannot_be_cancelled() -> None:
    item = action(status="executed")
    with pytest.raises(HTTPException) as exc:
        await cancel_action(_FakeDB(item), user(UserRole.BRANCH_SECRETARY), "a1")
    assert exc.value.status_code == 409


async def test_expired_action_is_marked_expired() -> None:
    item = action(expires_minutes=-1)
    with pytest.raises(HTTPException) as exc:
        await confirm_action(_FakeDB(item), user(UserRole.BRANCH_SECRETARY), "a1")
    assert exc.value.status_code == 409
    assert item.status == "expired"


async def test_expired_action_is_marked_on_load() -> None:
    item = action(expires_minutes=-1)
    loaded = await load_action(_FakeDB(item), user(UserRole.BRANCH_SECRETARY), "a1")
    assert loaded.status == "expired"


class _UpdateResult:
    rowcount = 3


class _ExpireDB:
    def __init__(self) -> None:
        self.committed = False

    async def execute(self, _statement: Any) -> _UpdateResult:
        return _UpdateResult()

    async def commit(self) -> None:
        self.committed = True


async def test_expire_pending_actions_returns_count() -> None:
    db = _ExpireDB()
    count = await expire_pending_actions(db)  # type: ignore[arg-type]
    assert count == 3
    assert db.committed


def test_school_rules_agent_tools_defaults_true() -> None:
    from app.schemas.school_business import Rules

    rules = Rules(
        expected_revision=0,
        year=2026,
        review_days=5,
        reminder_days=3,
        development_materials="按本校制度核验",
        archive_requirements="审核后确认归档",
        reason="初始化参数",
    )
    assert rules.agent_tools_enabled is True


async def test_confirm_is_fail_closed_for_member() -> None:
    item = action()
    with pytest.raises(HTTPException) as exc:
        await confirm_action(_FakeDB(item), user(UserRole.MEMBER), "a1")
    assert exc.value.status_code == 403


async def test_executed_action_cannot_be_confirmed_again() -> None:
    item = action(status="executed")
    with pytest.raises(HTTPException) as exc:
        await confirm_action(_FakeDB(item), user(UserRole.BRANCH_SECRETARY), "a1")
    assert exc.value.status_code == 409


async def test_rate_limited_planning_skips_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    async def deny(*_args, **_kwargs):
        raise HTTPException(429, "请求过于频繁，请稍后重试")

    async def explode(*_args, **_kwargs):
        raise AssertionError("限流后不应继续调用模型")

    monkeypatch.setattr(executor, "acquire", deny)
    monkeypatch.setattr(executor, "plan_tool", explode)
    monkeypatch.setattr(executor, "available_tools", lambda _user, _domain=None: [_fake_spec(None)])
    run = await executor.run_agent(
        question="测试",
        ctx=AgentContext(db=None, user=user(UserRole.BRANCH_SECRETARY), tenant_id="t1"),
        data_level=DataLevel.PUBLIC,
    )
    assert run.trace is None
    assert run.output is None


async def test_low_confidence_returns_clarification(monkeypatch: pytest.MonkeyPatch) -> None:
    async def allow(*_args, **_kwargs):
        return None

    async def fake_plan(*_args, **_kwargs):
        return ToolPlan(
            name="",
            domain="organization",
            confidence=0.2,
            clarify="organization",
        )

    monkeypatch.setattr(executor, "acquire", allow)
    monkeypatch.setattr(executor, "plan_tool", fake_plan)
    run = await executor.run_agent(
        question="帮我处理一下材料",
        ctx=AgentContext(db=None, user=user(UserRole.BRANCH_SECRETARY), tenant_id="t1"),
        data_level=DataLevel.PUBLIC,
    )
    assert run.clarification is not None
    assert run.clarification.original_question == "帮我处理一下材料"
    assert run.clarification.options[0]["domain"] == "organization"
    assert {item["domain"] for item in run.clarification.options} >= {
        "organization",
        "policy",
    }


async def test_meeting_draft_handler_creates_draft_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agent import tools

    class FakeActivityService:
        def __init__(self, _db, _user):
            pass

        async def initialize(self):
            return self

        async def create(self, body):
            return SimpleNamespace(
                id="meeting-1",
                title=body.title,
                scheduled_on=body.scheduled_on,
                review_status="draft",
            )

    monkeypatch.setattr(tools, "ActivityService", FakeActivityService)
    ctx = AgentContext(
        db=None,  # type: ignore[arg-type]
        user=user(UserRole.BRANCH_SECRETARY),
        tenant_id="t1",
    )
    output = await tools.create_meeting_draft(
        ctx,
        CreateMeetingDraftArgs(
            activity_type="party_lecture",
            title="专题党课",
            scheduled_on="2026-12-01",
        ),
    )
    assert output.data["meeting_id"] == "meeting-1"
    assert output.data["review_status"] == "draft"
    assert output.record_count == 1


def test_publicity_notice_requires_dates() -> None:
    with pytest.raises(ValidationError):
        CreateNoticeDraftArgs(category="publicity", title="公示", content="正文")
    with pytest.raises(ValidationError):
        CreateNoticeDraftArgs(
            category="publicity",
            title="公示",
            content="正文",
            starts_on="2026-12-02",
            expires_on="2026-12-01",
        )
    args = CreateNoticeDraftArgs(
        category="publicity",
        title="公示",
        content="正文",
        starts_on="2026-12-01",
        expires_on="2026-12-07",
    )
    assert args.category == "publicity"


def test_unique_match_handles_empty_single_and_ambiguous() -> None:
    items = [
        {"title": "参观校史馆主题党日", "content": {"starts_at": "2026-12-01T14:00"}},
        {"title": "参观校史馆主题党日", "content": {"starts_at": "2026-12-02T14:00"}},
    ]
    match = _unique_match(
        items,
        "校史馆",
        date_prefix="2026-12-02",
        not_found="未找到",
        ambiguous="存在多个",
    )
    assert match["content"]["starts_at"] == "2026-12-02T14:00"
    with pytest.raises(HTTPException) as exc:
        _unique_match(items, "校史馆", not_found="未找到", ambiguous="存在多个")
    assert exc.value.status_code == 409
    with pytest.raises(HTTPException) as exc:
        _unique_match(items, "党史馆", not_found="未找到", ambiguous="存在多个")
    assert exc.value.status_code == 404


async def test_prepare_enroll_event_resolves_offering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agent import tools

    class FakeEducationService:
        def __init__(self, _db, _user):
            pass

        async def list_records(self, _kind):
            return {
                "items": [
                    {
                        "id": "event-1",
                        "title": "参观校史馆主题党日",
                        "status": "published",
                        "content": {
                            "starts_at": "2026-12-01T14:00",
                            "location": "校史馆",
                        },
                    }
                ]
            }

    monkeypatch.setattr(tools, "EducationService", FakeEducationService)
    ctx = AgentContext(db=None, user=user(UserRole.MEMBER), tenant_id="t1")
    prepared = await tools.prepare_enroll_event(ctx, EnrollEventArgs(title="校史馆"))
    assert prepared.offering_id == "event-1"
    assert prepared.starts_at == "2026-12-01T14:00"
    assert prepared.location == "校史馆"


async def test_prepare_save_note_requires_started_course(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agent import tools

    class FakeEducationService:
        def __init__(self, _db, _user):
            pass

        async def list_records(self, _kind):
            return {
                "items": [
                    {
                        "id": "course-1",
                        "title": "入党积极分子培训",
                        "status": "published",
                        "own": {"status": "enrolled"},
                        "content": {"reading_text": "学习材料"},
                    }
                ]
            }

    monkeypatch.setattr(tools, "EducationService", FakeEducationService)
    ctx = AgentContext(db=None, user=user(UserRole.MEMBER), tenant_id="t1")
    prepared = await tools.prepare_save_note(
        ctx, SaveNoteArgs(course_title="积极分子", note="学习心得")
    )
    assert prepared.offering_id == "course-1"
    assert prepared.material_id == "reading"


async def test_prepare_send_reminder_resolves_own_org(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agent import tools

    orgs = [
        SimpleNamespace(id="branch-1", name="第一支部", org_type="branch"),
        SimpleNamespace(id="branch-2", name="第二支部", org_type="branch"),
    ]

    async def fake_visible(_db, _user):
        return orgs

    monkeypatch.setattr(tools, "visible_org_units", fake_visible)
    ctx = AgentContext(db=None, user=user(UserRole.BRANCH_SECRETARY), tenant_id="t1")
    prepared = await tools.prepare_send_reminder(
        ctx, SendReminderArgs(title="材料提醒", content="请周五前提交", audience="本支部")
    )
    assert prepared.org_unit_id == "branch-1"
    assert prepared.audience_name == "第一支部"


async def test_prepare_send_reminder_rejects_ambiguous_org(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agent import tools

    orgs = [
        SimpleNamespace(id="branch-1", name="第一支部", org_type="branch"),
        SimpleNamespace(id="group-1", name="第一党小组", org_type="branch"),
    ]

    async def fake_visible(_db, _user):
        return orgs

    monkeypatch.setattr(tools, "visible_org_units", fake_visible)
    ctx = AgentContext(db=None, user=user(UserRole.BRANCH_SECRETARY), tenant_id="t1")
    with pytest.raises(HTTPException) as exc:
        await tools.prepare_send_reminder(
            ctx, SendReminderArgs(title="材料提醒", content="请周五前提交", audience="第一")
        )
    assert exc.value.status_code == 409


async def test_notice_draft_handler_creates_draft_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agent import tools

    class FakeSchoolService:
        def __init__(self, _db, _user):
            pass

        async def create(self, kind, body):
            assert kind == "notice"
            return SimpleNamespace(id="notice-1", title=body.title, status="draft")

    monkeypatch.setattr(tools, "SchoolBusinessService", FakeSchoolService)
    ctx = AgentContext(
        db=None,  # type: ignore[arg-type]
        user=user(UserRole.SCHOOL_ADMIN),
        tenant_id="t1",
    )
    output = await tools.create_notice_draft(
        ctx,
        CreateNoticeDraftArgs(category="notice", title="工作提示", content="请各支部按时报送。"),
    )
    assert output.data["notice_id"] == "notice-1"
    assert output.data["status"] == "draft"


async def test_confirm_executes_draft_and_marks_executed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.agent import actions

    spec = ToolSpec(
        name="fake_draft",
        title="测试草稿",
        description="仅用于测试",
        args_model=_EmptyArgs,
        handler=_fake_handler,
        domain=Domain.ORGANIZATION,
        requires_confirmation=True,
    )
    monkeypatch.setattr(actions, "get_tool", lambda _name: spec)
    monkeypatch.setattr(actions, "available_tools", lambda _user: [spec])
    item = action(tool_name="fake_draft")
    result, output = await confirm_action(_FakeDB(item), user(UserRole.BRANCH_SECRETARY), "a1")
    assert result.status == "executed"
    assert result.result == {}
    assert output.text == "测试数据"


class _TitleArgs(BaseModel):
    title: str = Field(min_length=2)


async def test_confirm_applies_editable_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agent import actions

    seen: dict[str, str] = {}

    async def handler(_ctx: AgentContext, args: _TitleArgs) -> ToolOutput:
        seen["title"] = args.title
        return ToolOutput(summary="已生成", text="")

    spec = ToolSpec(
        name="fake_draft",
        title="测试草稿",
        description="仅用于测试",
        args_model=_TitleArgs,
        handler=handler,
        domain=Domain.ORGANIZATION,
        requires_confirmation=True,
        editable_fields=frozenset({"title"}),
    )
    monkeypatch.setattr(actions, "get_tool", lambda _name: spec)
    monkeypatch.setattr(actions, "available_tools", lambda _user: [spec])
    item = action(tool_name="fake_draft", args={"title": "旧标题"})
    result, _output = await confirm_action(
        _FakeDB(item),
        user(UserRole.BRANCH_SECRETARY),
        "a1",
        overrides={"title": "新标题"},
    )
    assert seen["title"] == "新标题"
    assert result.confirmed_args == {"title": "新标题"}
    assert result.edited_at is not None
    assert changed_fields(result) == ["title"]


async def test_confirm_rejects_non_editable_field(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agent import actions

    spec = ToolSpec(
        name="fake_draft",
        title="测试草稿",
        description="仅用于测试",
        args_model=_TitleArgs,
        handler=_fake_handler,
        domain=Domain.ORGANIZATION,
        requires_confirmation=True,
        editable_fields=frozenset({"title"}),
    )
    monkeypatch.setattr(actions, "get_tool", lambda _name: spec)
    monkeypatch.setattr(actions, "available_tools", lambda _user: [spec])
    item = action(tool_name="fake_draft", args={"title": "原标题"})
    with pytest.raises(HTTPException) as exc:
        await confirm_action(
            _FakeDB(item),
            user(UserRole.BRANCH_SECRETARY),
            "a1",
            overrides={"content": "不允许修改"},
        )
    assert exc.value.status_code == 400
    assert item.status == "pending"


async def test_invalid_overrides_keep_action_pending(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agent import actions

    spec = ToolSpec(
        name="fake_draft",
        title="测试草稿",
        description="仅用于测试",
        args_model=_TitleArgs,
        handler=_fake_handler,
        domain=Domain.ORGANIZATION,
        requires_confirmation=True,
        editable_fields=frozenset({"title"}),
    )
    monkeypatch.setattr(actions, "get_tool", lambda _name: spec)
    monkeypatch.setattr(actions, "available_tools", lambda _user: [spec])
    item = action(tool_name="fake_draft", args={"title": "原标题"})
    with pytest.raises(HTTPException) as exc:
        await confirm_action(
            _FakeDB(item),
            user(UserRole.BRANCH_SECRETARY),
            "a1",
            overrides={"title": "x"},
        )
    assert exc.value.status_code == 422
    assert item.status == "pending"
    assert item.confirmed_args is None
