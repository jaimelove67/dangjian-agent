"""只读工具：组织进度、个人待办与会议情况。

所有查询都限定当前租户，并按当前账号可见组织范围过滤；
工具不写库、不改变业务状态。
"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select

from app.agent.schemas import AgentContext, ToolOutput, ToolSpec
from app.core.domains import Domain
from app.core.security import Permission
from app.models.meeting import MeetingRecord
from app.models.member import MemberMaterial, MemberProfile, MemberReminder
from app.models.user import UserRole
from app.schemas.education import StudyNote
from app.schemas.meeting import ActivityCreate
from app.schemas.school_business import NoticeCreate
from app.services.activity_service import ACTIVITY_TYPES, ActivityService
from app.services.education_service import EducationService
from app.services.internal_notification_service import InternalNotificationService
from app.services.org_scope import visible_org_units
from app.services.qa_scope_context import SCOPE_ROLES, build_scope_context
from app.services.school_business_service import SchoolBusinessService

REMINDER_LABELS = {
    "higher_record": "上级备案",
    "party_group": "编入党小组",
    "oath": "入党宣誓",
    "probationary_expiration": "预备期届满",
    "probationary_expiration_advance": "预备期即将届满",
    "material_submission": "材料提交",
    "material_submission_advance": "材料提交临近",
    "training_period": "培养期",
    "training_period_advance": "培养期临近",
    "meeting_discussion": "会议讨论",
    "meeting_discussion_advance": "会议讨论临近",
}
MEETING_STATUS_LABELS = {
    "draft": "草稿",
    "pending": "待审核",
    "approved": "已通过",
    "returned": "已退回",
}


class NoArgs(BaseModel):
    """无参数工具。"""


class MyTasksArgs(BaseModel):
    """待办查询参数。"""

    limit: int = Field(5, ge=1, le=20, description="最多返回几类事项")


class MeetingStatusArgs(BaseModel):
    """会议查询参数。"""

    days: int = Field(30, ge=7, le=180, description="回看天数")


class CreateMeetingDraftArgs(BaseModel):
    """会议草稿参数；只登记计划，不生成会议记录、决议或归档。"""

    activity_type: Literal[
        "branch_member_meeting",
        "branch_committee_meeting",
        "party_group_meeting",
        "party_lecture",
        "organizational_life_meeting",
        "other",
    ] = Field("branch_member_meeting", description="会议类型")
    title: str = Field(min_length=2, max_length=100, description="会议标题")
    scheduled_on: date = Field(description="计划召开日期")
    host: str = Field("", max_length=100, description="主持人")
    location: str = Field("", max_length=200, description="地点")
    meeting_time: str = Field("", max_length=20, description="时间")
    agenda: str = Field("", max_length=5000, description="议程")
    notice: str = Field("", max_length=5000, description="通知")

    @field_validator("activity_type", mode="before")
    @classmethod
    def normalize_activity_type(cls, value: object) -> object:
        """兼容模型输出的中文会议类型。"""
        if not isinstance(value, str):
            return value
        return {
            "支部大会": "branch_member_meeting",
            "支部党员大会": "branch_member_meeting",
            "支委会": "branch_committee_meeting",
            "党小组会": "party_group_meeting",
            "党课": "party_lecture",
            "组织生活会": "organizational_life_meeting",
        }.get(value.strip(), value)


class CreateNoticeDraftArgs(BaseModel):
    """学校通知或公示草稿；公示必须同时给出起止日期。"""

    category: Literal["notice", "publicity"] = Field("notice", description="notice 或 publicity")
    title: str = Field(min_length=1, max_length=200, description="标题")
    content: str = Field(min_length=1, max_length=10000, description="正文")
    starts_on: date | None = Field(None, description="公示开始日期")
    expires_on: date | None = Field(None, description="公示截止日期")

    @model_validator(mode="after")
    def check_dates(self) -> "CreateNoticeDraftArgs":
        if self.category == "publicity" and (self.starts_on is None or self.expires_on is None):
            raise ValueError("公示须填写开始和截止日期")
        if self.starts_on and self.expires_on and self.starts_on > self.expires_on:
            raise ValueError("开始日期不能晚于截止日期")
        return self


class EnrollEventArgs(BaseModel):
    """本人报名活动：先按标题/日期解析成明确的课程编号。"""

    title: str = Field(min_length=2, max_length=100, description="活动名称中的连续文字")
    event_date: date | None = Field(None, description="活动开始日期，可选")
    offering_id: str | None = Field(None, description="服务端解析出的活动编号")
    starts_at: str = Field("", description="服务端解析出的活动时间")
    location: str = Field("", description="服务端解析出的活动地点")


class SaveNoteArgs(BaseModel):
    """本人保存课程笔记：先按课程名称解析成明确的课程编号。"""

    course_title: str = Field(min_length=2, max_length=100, description="课程名称中的连续文字")
    note: str = Field(min_length=1, max_length=5000, description="笔记内容")
    material: Literal["reading", "lesson"] = Field("reading", description="reading 或 lesson")
    offering_id: str | None = Field(None, description="服务端解析出的课程编号")
    title: str = Field("", description="服务端解析出的课程名称")
    material_id: str = Field("", description="服务端解析出的资料分区")


def _unique_match(
    items: list[dict[str, Any]],
    title: str,
    *,
    date_prefix: str = "",
    not_found: str,
    ambiguous: str,
) -> dict[str, Any]:
    """按标题（和可选日期）匹配唯一一条业务记录。"""
    matches = [item for item in items if title.strip() in str(item.get("title", ""))]
    if date_prefix:
        matches = [
            item
            for item in matches
            if str((item.get("content") or {}).get("starts_at", "")).startswith(date_prefix)
        ]
    if not matches:
        raise HTTPException(404, not_found)
    if len(matches) > 1:
        raise HTTPException(409, ambiguous)
    return matches[0]


class SendReminderArgs(BaseModel):
    """发送站内提醒；受众名称在准备阶段解析成明确组织。"""

    title: str = Field(min_length=2, max_length=100, description="提醒标题")
    content: str = Field(min_length=2, max_length=2000, description="提醒正文")
    category: Literal["reminder", "study", "meeting", "material", "other"] = Field(
        "reminder", description="提醒类别"
    )
    audience: str = Field("", max_length=100, description="组织名称；留空表示本人所在组织")
    org_unit_id: str | None = Field(None, description="服务端解析出的组织编号")
    audience_name: str = Field("", description="服务端解析出的组织名称")


async def _org_scope_ids(ctx: AgentContext) -> list[str]:
    orgs = await visible_org_units(ctx.db, ctx.user)
    return [str(org.id) for org in orgs]


async def org_progress(ctx: AgentContext, _args: NoArgs) -> ToolOutput:
    """授权范围内的组织统计，复用问答已有的聚合口径。"""
    scope = await build_scope_context(ctx.db, ctx.user)
    if not scope.has_content:
        return ToolOutput(summary="当前账号没有组织统计范围", text="")
    return ToolOutput(
        summary="已读取授权范围内的组织统计",
        text="[系统实时数据：组织统计]\n" + scope.text,
        warnings=list(scope.warnings) + ["组织统计来自业务台账，仅用于说明现状，不作为制度依据。"],
    )


async def my_tasks(ctx: AgentContext, args: MyTasksArgs) -> ToolOutput:
    """当前账号的待办：待审材料与未办结提醒。"""
    user = ctx.user
    tenant_id = str(user.tenant_id)
    limit = args.limit
    is_manager = user.role in SCOPE_ROLES

    if is_manager:
        org_ids = await _org_scope_ids(ctx)
        if not org_ids:
            return ToolOutput(summary="当前账号没有可见组织范围", text="")
        material_conditions: tuple[Any, ...] = (
            MemberMaterial.tenant_id == tenant_id,
            MemberMaterial.org_unit_id.in_(org_ids),
            MemberMaterial.is_deleted.is_(False),
            MemberMaterial.review_status == "pending",
        )
        reminder_conditions: tuple[Any, ...] = (
            MemberReminder.tenant_id == tenant_id,
            MemberReminder.org_unit_id.in_(org_ids),
            MemberReminder.is_deleted.is_(False),
            MemberReminder.status == "open",
        )
        heading = "[系统实时数据：组织待办]"
    else:
        profile = (
            await ctx.db.execute(
                select(MemberProfile).where(
                    MemberProfile.tenant_id == tenant_id,
                    MemberProfile.user_id == str(user.id),
                    MemberProfile.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if profile is None:
            return ToolOutput(
                summary="未找到本人党员档案",
                text="未找到与当前账号关联的本人党员档案，暂时无法查询本人待办。",
            )
        material_conditions = (
            MemberMaterial.tenant_id == tenant_id,
            MemberMaterial.profile_id == str(profile.id),
            MemberMaterial.is_deleted.is_(False),
            MemberMaterial.review_status == "pending",
        )
        reminder_conditions = (
            MemberReminder.tenant_id == tenant_id,
            MemberReminder.profile_id == str(profile.id),
            MemberReminder.is_deleted.is_(False),
            MemberReminder.status == "open",
        )
        heading = "[系统实时数据：本人待办]"

    pending_materials = (
        await ctx.db.scalar(select(func.count(MemberMaterial.id)).where(*material_conditions))
    ) or 0
    open_reminders = (
        await ctx.db.scalar(select(func.count(MemberReminder.id)).where(*reminder_conditions))
    ) or 0
    overdue = (
        await ctx.db.scalar(
            select(func.count(MemberReminder.id)).where(
                *reminder_conditions, MemberReminder.due_on < date.today()
            )
        )
    ) or 0

    material_rows = (
        await ctx.db.execute(
            select(
                MemberMaterial.material_type,
                func.count(MemberMaterial.id),
            )
            .where(*material_conditions)
            .group_by(MemberMaterial.material_type)
            .order_by(func.count(MemberMaterial.id).desc())
            .limit(limit)
        )
    ).all()
    reminder_rows = (
        await ctx.db.execute(
            select(
                MemberReminder.kind,
                func.count(MemberReminder.id),
            )
            .where(*reminder_conditions)
            .group_by(MemberReminder.kind)
            .order_by(func.count(MemberReminder.id).desc())
            .limit(limit)
        )
    ).all()
    due_soon = (
        await ctx.db.scalar(
            select(func.count(MemberReminder.id)).where(
                *reminder_conditions,
                MemberReminder.due_on >= date.today(),
                MemberReminder.due_on <= date.today() + timedelta(days=7),
            )
        )
    ) or 0

    # 只返回汇总数字和事项类型：其他党员的姓名不进入模型提示词。
    lines = [
        heading,
        f"待审材料：{pending_materials} 份",
        f"未办结提醒：{open_reminders} 条，其中逾期 {overdue} 条、七日内到期 {due_soon} 条",
    ]
    if material_rows:
        lines.append("待审材料按类型：")
        for material_type, count in material_rows:
            lines.append(f"- {material_type or '未标注类型'}：{count} 份")
    if reminder_rows:
        lines.append("未办结提醒按类型：")
        for kind, count in reminder_rows:
            lines.append(f"- {REMINDER_LABELS.get(kind, kind)}：{count} 条")
    return ToolOutput(
        summary=f"待审材料 {pending_materials} 份、未办结提醒 {open_reminders} 条",
        text="\n".join(lines),
        data={
            "pending_materials": pending_materials,
            "open_reminders": open_reminders,
            "overdue_reminders": overdue,
        },
        warnings=["待办数据来自业务台账，仅用于说明当前状态，不作为制度依据。"],
        record_count=pending_materials + open_reminders,
    )


async def meeting_status(ctx: AgentContext, args: MeetingStatusArgs) -> ToolOutput:
    """授权范围内的会议记录与归档情况。"""
    org_list = await visible_org_units(ctx.db, ctx.user)
    org_ids = [str(org.id) for org in org_list]
    if not org_ids:
        return ToolOutput(summary="当前账号没有可见组织范围", text="")
    orgs = {str(org.id): org.name for org in org_list}
    since = date.today() - timedelta(days=args.days)
    conditions = (
        MeetingRecord.tenant_id == ctx.tenant_id,
        MeetingRecord.org_unit_id.in_(org_ids),
        MeetingRecord.is_deleted.is_(False),
        MeetingRecord.scheduled_on >= since,
    )
    records = list(
        (
            await ctx.db.execute(
                select(MeetingRecord)
                .where(*conditions)
                .order_by(MeetingRecord.scheduled_on.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    if not records:
        return ToolOutput(
            summary=f"近 {args.days} 天没有会议记录",
            text=f"[系统实时数据：会议情况]\n近 {args.days} 天授权范围内没有会议记录。",
        )

    counts = Counter(record.review_status or "draft" for record in records)
    archived = sum(1 for record in records if record.archived_at is not None)
    held_not_archived = sum(
        1 for record in records if record.held_on is not None and record.archived_at is None
    )
    lines = [f"[系统实时数据：会议情况（近 {args.days} 天）]", f"会议记录：{len(records)} 条"]
    lines.append(
        "状态分布："
        + "；".join(
            f"{MEETING_STATUS_LABELS.get(status, status)} {count}"
            for status, count in counts.items()
        )
    )
    lines.append(f"已归档：{archived} 条；已召开未归档：{held_not_archived} 条")
    lines.append("最近会议：")
    for record in records[:5]:
        status = MEETING_STATUS_LABELS.get(record.review_status or "draft", record.review_status)
        org_name = orgs.get(str(record.org_unit_id), "未知组织")
        date_text = record.held_on or record.scheduled_on
        # 只列会议类型与状态，不把会议标题（可能含党员姓名）发送给模型。
        activity = ACTIVITY_TYPES.get(record.activity_type, record.activity_type)
        lines.append(f"- {date_text} · {activity} · {org_name} · {status}")
    return ToolOutput(
        summary=f"近 {args.days} 天会议 {len(records)} 条，已归档 {archived} 条",
        text="\n".join(lines),
        data={
            "records": len(records),
            "archived": archived,
            "held_not_archived": held_not_archived,
            "status_counts": dict(counts),
        },
        warnings=["会议数据来自业务台账，仅用于说明当前状态，不作为制度依据。"],
        record_count=len(records),
    )


async def create_meeting_draft(ctx: AgentContext, args: CreateMeetingDraftArgs) -> ToolOutput:
    """生成一次组织生活计划草稿；不写会议记录、决议或归档状态。"""
    org_unit_id = str(ctx.user.org_unit_id or "")
    if not org_unit_id:
        raise HTTPException(409, "当前账号未归属支部，无法生成会议草稿")
    service = await ActivityService(ctx.db, ctx.user).initialize()
    record = await service.create(
        ActivityCreate(
            org_unit_id=org_unit_id,
            activity_type=args.activity_type,
            title=args.title,
            scheduled_on=args.scheduled_on,
            host=args.host,
            location=args.location,
            meeting_time=args.meeting_time,
            agenda=args.agenda,
            notice=args.notice,
            reason="智能体根据用户确认生成会议草稿",
        )
    )
    return ToolOutput(
        summary=f"已生成会议草稿：{record.title}",
        text="",
        data={
            "meeting_id": str(record.id),
            "title": record.title,
            "scheduled_on": record.scheduled_on.isoformat(),
            "review_status": record.review_status or "draft",
        },
        record_count=1,
    )


async def create_notice_draft(ctx: AgentContext, args: CreateNoticeDraftArgs) -> ToolOutput:
    """生成学校通知或公示草稿；不发布、不归档。"""
    org_unit_id = str(ctx.user.org_unit_id or "")
    if not org_unit_id:
        raise HTTPException(409, "当前账号未归属学校，无法生成通知草稿")
    service = SchoolBusinessService(ctx.db, ctx.user)
    row = await service.create(
        "notice",
        NoticeCreate(
            org_unit_id=org_unit_id,
            category=args.category,
            title=args.title,
            content=args.content,
            starts_on=args.starts_on,
            expires_on=args.expires_on,
        ),
    )
    return ToolOutput(
        summary=f"已生成通知草稿：{row.title}",
        text="",
        data={
            "notice_id": str(row.id),
            "title": row.title,
            "category": args.category,
            "status": row.status,
        },
        record_count=1,
    )


async def prepare_enroll_event(ctx: AgentContext, args: EnrollEventArgs) -> EnrollEventArgs:
    """把活动名称解析成当前账号可见的唯一已发布活动。"""
    service = EducationService(ctx.db, ctx.user)
    records = (await service.list_records("event"))["items"]
    candidates = [item for item in records if item.get("status") == "published" and item.get("id")]
    match = _unique_match(
        candidates,
        args.title,
        date_prefix=args.event_date.isoformat() if args.event_date else "",
        not_found="未找到匹配的已发布活动，请补充更完整的活动名称",
        ambiguous="匹配到多个活动，请补充日期或更完整的名称",
    )
    content = match.get("content") or {}
    return args.model_copy(
        update={
            "offering_id": str(match["id"]),
            "title": str(match["title"]),
            "starts_at": str(content.get("starts_at", "")),
            "location": str(content.get("location", "")),
        }
    )


async def enroll_my_event(ctx: AgentContext, args: EnrollEventArgs) -> ToolOutput:
    """报名当前账号可见的已发布活动；截止时间与名额由服务层校验。"""
    if not args.offering_id:
        raise HTTPException(409, "未确认具体活动，请补充活动名称")
    service = EducationService(ctx.db, ctx.user)
    row = await service.offering(args.offering_id)
    enrollment = await service.enroll(row)
    return ToolOutput(
        summary=f"已报名：{row.title}",
        text="",
        data={
            "offering_id": str(row.id),
            "title": row.title,
            "kind": row.kind,
            "status": enrollment.status,
        },
        record_count=1,
    )


async def prepare_save_note(ctx: AgentContext, args: SaveNoteArgs) -> SaveNoteArgs:
    """把课程名称解析成当前账号已开始学习的唯一课程。"""
    service = EducationService(ctx.db, ctx.user)
    records = (await service.list_records("course"))["items"]
    candidates = [
        item
        for item in records
        if item.get("status") == "published"
        and item.get("id")
        and (item.get("own") or {}).get("status") not in (None, "cancelled")
    ]
    match = _unique_match(
        candidates,
        args.course_title,
        not_found="未找到你已开始学习的课程，请先进入课程再保存笔记",
        ambiguous="匹配到多门课程，请补充更完整的课程名称",
    )
    content = match.get("content") or {}
    if args.material == "reading" and not (
        content.get("reading_text") or content.get("description")
    ):
        raise HTTPException(422, "该课程没有课程资料，请改用视频笔记")
    if args.material == "lesson" and not content.get("video_url"):
        raise HTTPException(422, "该课程没有视频，请改用课程资料笔记")
    return args.model_copy(
        update={
            "offering_id": str(match["id"]),
            "title": str(match["title"]),
            "material_id": args.material,
        }
    )


async def save_my_note(ctx: AgentContext, args: SaveNoteArgs) -> ToolOutput:
    """保存当前账号的课程笔记；课程、报名与资料分区由服务层校验。"""
    if not args.offering_id:
        raise HTTPException(409, "未确认具体课程，请补充课程名称")
    service = EducationService(ctx.db, ctx.user)
    row = await service.offering(args.offering_id)
    enrollment = await service.save_note(row, StudyNote(note=args.note, material_id=args.material))
    return ToolOutput(
        summary=f"已保存笔记：{row.title}",
        text="",
        data={
            "offering_id": str(row.id),
            "title": row.title,
            "material_id": args.material,
            "status": enrollment.status,
        },
        record_count=1,
    )


async def prepare_send_reminder(ctx: AgentContext, args: SendReminderArgs) -> SendReminderArgs:
    """把组织名称解析成当前账号管理范围内的唯一组织。"""
    orgs = await visible_org_units(ctx.db, ctx.user)
    if not orgs:
        raise HTTPException(403, "当前账号没有可发送提醒的组织范围")
    name = args.audience.strip()
    aliases = {
        "全校": "school",
        "学校": "school",
        "本院系": "department",
        "院系": "department",
        "本支部": "branch",
        "支部": "branch",
    }
    if not name:
        candidates = [org for org in orgs if str(org.id) == str(ctx.user.org_unit_id)]
    elif name in aliases:
        candidates = [org for org in orgs if org.org_type == aliases[name]]
        own = [org for org in candidates if str(org.id) == str(ctx.user.org_unit_id)]
        if own:
            candidates = own
    else:
        candidates = [org for org in orgs if name in str(org.name)]
    if not candidates:
        raise HTTPException(404, "未找到匹配的组织，请补充更完整的组织名称")
    if len(candidates) > 1:
        raise HTTPException(409, "匹配到多个组织，请补充更完整的组织名称")
    target = candidates[0]
    return args.model_copy(
        update={
            "org_unit_id": str(target.id),
            "audience_name": str(target.name),
        }
    )


async def send_internal_reminder(ctx: AgentContext, args: SendReminderArgs) -> ToolOutput:
    """发送站内提醒；受众范围由服务层再次校验。"""
    if not args.org_unit_id:
        raise HTTPException(409, "未确认接收组织，请补充组织名称")
    service = InternalNotificationService(ctx.db, ctx.user)
    row = await service.send(
        title=args.title,
        content=args.content,
        category=args.category,
        org_unit_id=args.org_unit_id,
    )
    return ToolOutput(
        summary=f"已发送站内提醒：{row.title}",
        text="",
        data={
            "notification_id": str(row.id),
            "title": row.title,
            "audience": args.audience_name,
            "category": row.category,
        },
        record_count=1,
    )


TOOL_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="org_progress",
        title="组织进度统计",
        description=(
            "查看当前账号授权范围内的党员数量、阶段分布和组织生活数量；"
            "不返回待审材料或提醒明细，待办类问题请使用 my_tasks。"
        ),
        args_model=NoArgs,
        handler=org_progress,
        domain=Domain.ORGANIZATION,
        permission=Permission.MEMBER_QUERY,
    ),
    ToolSpec(
        name="my_tasks",
        title="待办与提醒",
        description=(
            "查看当前账号的待审材料与未办结提醒，包括逾期和七日内到期数量；"
            "回答“还有多少材料待审核/待核验”“我有哪些待办”时使用本工具。"
        ),
        args_model=MyTasksArgs,
        handler=my_tasks,
        domain=Domain.ORGANIZATION,
        permission=Permission.QA_ASK,
    ),
    ToolSpec(
        name="meeting_status",
        title="会议与归档情况",
        description="查看授权范围内近期的会议记录、审核状态、已召开未归档数量。",
        args_model=MeetingStatusArgs,
        handler=meeting_status,
        domain=Domain.MEETING,
        permission=Permission.MEETING_QUERY,
    ),
    ToolSpec(
        name="create_meeting_draft",
        title="生成会议草稿",
        description=(
            "按用户给出的会议类型、标题和计划日期生成组织生活计划草稿；"
            "只生成草稿，不生成会议记录、参会名单、决议或归档。"
        ),
        args_model=CreateMeetingDraftArgs,
        handler=create_meeting_draft,
        domain=Domain.MEETING,
        permission=Permission.MEETING_MANAGE,
        requires_confirmation=True,
        roles=frozenset({UserRole.BRANCH_SECRETARY, UserRole.ORGANIZER}),
        editable_fields=frozenset(
            {
                "activity_type",
                "title",
                "scheduled_on",
                "host",
                "location",
                "meeting_time",
                "agenda",
                "notice",
            }
        ),
    ),
    ToolSpec(
        name="create_notice_draft",
        title="生成通知草稿",
        description=(
            "按用户给出的标题与正文生成学校通知或公示草稿；"
            "只生成草稿，不发布、不归档，公示须同时给出起止日期。"
        ),
        args_model=CreateNoticeDraftArgs,
        handler=create_notice_draft,
        domain=Domain.NOTIFICATION,
        requires_confirmation=True,
        roles=frozenset({UserRole.SCHOOL_ADMIN}),
        editable_fields=frozenset({"category", "title", "content", "starts_on", "expires_on"}),
    ),
    ToolSpec(
        name="enroll_my_event",
        title="报名主题党日",
        description=(
            "按活动名称报名当前账号可见的已发布主题党日活动；只要活动名称即可，"
            "不需要日期，报名截止时间、名额和重复报名由服务端校验。"
        ),
        args_model=EnrollEventArgs,
        handler=enroll_my_event,
        domain=Domain.LEARNING,
        permission=Permission.EDUCATION_QUERY,
        requires_confirmation=True,
        prepare=prepare_enroll_event,
    ),
    ToolSpec(
        name="save_my_note",
        title="保存课程笔记",
        description=(
            "为当前账号已开始学习的课程保存本人笔记；"
            "课程必须已发布且本人已开始学习，视频或资料分区由服务端校验。"
        ),
        args_model=SaveNoteArgs,
        handler=save_my_note,
        domain=Domain.LEARNING,
        permission=Permission.EDUCATION_QUERY,
        requires_confirmation=True,
        prepare=prepare_save_note,
        editable_fields=frozenset({"note"}),
    ),
    ToolSpec(
        name="send_internal_reminder",
        title="发送站内提醒",
        description=(
            "向当前账号管理范围内的组织发送站内提醒；" "受众范围、撤回权限和接收记录由服务端校验。"
        ),
        args_model=SendReminderArgs,
        handler=send_internal_reminder,
        domain=Domain.NOTIFICATION,
        permission=Permission.NOTIFICATION_SEND,
        requires_confirmation=True,
        roles=frozenset(
            {
                UserRole.SCHOOL_ADMIN,
                UserRole.DEPARTMENT_ADMIN,
                UserRole.BRANCH_SECRETARY,
                UserRole.ORGANIZER,
            }
        ),
        prepare=prepare_send_reminder,
        editable_fields=frozenset({"title", "content", "category"}),
    ),
)
