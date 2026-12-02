"""学生端「我的发展进度」只读视图。

规则口径与组织端完全一致：阶段链取 ``member_stages.DEVELOPMENT_PATH``，流转规则、
时限、材料清单取 ``load_stage_rules()``，卷内目录核对直接复用
``MemberDevelopment.archive_checklist()``。本模块只做"按本人视角重排"，
不另写一套阶段顺序或材料清单，避免与组织端漂移。

可见边界：本人只看自己的阶段、日期、材料名称与归档状态；
材料正文、审核意见、他人材料一律不返回。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.member import MemberMaterial, MemberProfile, MemberStageHistory
from app.models.user import User
from app.rules.archive_checklist import (
    ARCHIVE_CHECKLIST,
    STATUS_ARCHIVED,
    STATUS_MISSING,
    STATUS_NOT_APPLICABLE,
)
from app.rules.member_stages import (
    DEVELOPMENT_PATH,
    STAGE_LABELS,
    MemberStage,
    load_stage_rules,
)
from app.schemas.member_self import (
    SelfDevelopmentProgress,
    SelfMaterialItem,
    SelfNextStage,
    SelfStageNode,
)
from app.services.member_service import MemberDevelopment

#: 学校明确要求对学生开放的材料项；其余项只显示"是否已归档"。
SELF_READABLE_KEYWORDS: tuple[str, ...] = (
    "入党申请书",
    "思想汇报",
    "自传",
    "转正申请书",
    "函调材料",
)

#: 由本人撰写或提交的材料；其余由支部登记形成。
SELF_SUBMITTED_KEYWORDS: tuple[str, ...] = (
    "入党申请书",
    "思想汇报",
    "自传",
    "转正申请书",
)

NOTICE = (
    "本页只显示本人发展进度与材料归档状态。材料正文、审核意见和他人材料由党组织按权限保管，"
    "本人不可查看；阶段变更与材料归档以组织登记为准。"
)


def _classify(entry: Any) -> tuple[str, str]:
    """材料归属与可见性：按手册项名与对应归档类型判断，不改动手册口径。"""
    haystack = "、".join((entry.name, *entry.material_types))
    provider = (
        "self" if any(word in haystack for word in SELF_SUBMITTED_KEYWORDS) else "organization"
    )
    visibility = (
        "self" if any(word in haystack for word in SELF_READABLE_KEYWORDS) else "progress_only"
    )
    return provider, visibility


async def _stage_dates(
    db: AsyncSession, tenant_id: str, profile_id: str
) -> dict[str, date]:
    """已登记的阶段变更日期；同一阶段多次登记时取最后一次。"""
    rows = (
        (
            await db.execute(
                select(MemberStageHistory)
                .where(
                    MemberStageHistory.tenant_id == tenant_id,
                    MemberStageHistory.profile_id == profile_id,
                    MemberStageHistory.is_deleted.is_(False),
                )
                .order_by(
                    MemberStageHistory.decision_date.asc(),
                    MemberStageHistory.created_at.asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    dates: dict[str, date] = {}
    for row in rows:
        dates[str(row.to_stage)] = row.decision_date
    return dates


async def _application_date(
    db: AsyncSession, tenant_id: str, profile_id: str
) -> date | None:
    """"申请满 6 个月"的锚点：最早一份已核验入党申请书的落款日期。

    与阶段流转的校验口径一致，不用建档日期或组织收到日期代替。
    """
    values = (
        (
            await db.execute(
                select(MemberMaterial.document_date).where(
                    MemberMaterial.tenant_id == tenant_id,
                    MemberMaterial.profile_id == profile_id,
                    MemberMaterial.material_type == "入党申请书",
                    MemberMaterial.review_status == "approved",
                    MemberMaterial.user_id.is_(None),
                    MemberMaterial.submission_key.is_(None),
                    MemberMaterial.is_deleted.is_(False),
                    MemberMaterial.document_date.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    return min(values) if values else None


def _stages(profile: MemberProfile, stage: MemberStage, rank: int | None, today: date,
            dates: dict[str, date]) -> list[SelfStageNode]:
    nodes: list[SelfStageNode] = []
    for index, node in enumerate(DEVELOPMENT_PATH):
        if rank is None:
            status = "current" if node == stage else "pending"
        elif index < rank:
            status = "done"
        elif index == rank:
            status = "current"
        else:
            status = "pending"
        entered = dates.get(node.value)
        if entered is None and node == stage:
            entered = profile.stage_joined_on
        nodes.append(
            SelfStageNode(
                stage=node.value,
                label=STAGE_LABELS[node],
                status=status,
                entered_on=entered.isoformat() if entered else None,
                days_in_stage=(
                    (today - entered).days if node == stage and entered else None
                ),
            )
        )
    return nodes


def _material_items(checklist: dict[str, Any]) -> list[SelfMaterialItem]:
    """把卷内目录核对结果转成本人清单，跳过"阶段未到"的项。"""
    by_code = {entry.code: entry for entry in ARCHIVE_CHECKLIST}
    items: list[SelfMaterialItem] = []
    for section in checklist.get("sections", []):
        for row in section.get("items", []):
            if row.get("status") == STATUS_NOT_APPLICABLE:
                continue
            entry = by_code.get(str(row.get("code")))
            if entry is None:
                continue
            provider, visibility = _classify(entry)
            # 只列必备项与本人需要提交/可查看的项，避免把 38 项全倒给学生。
            if not entry.required and visibility != "self":
                continue
            document_date = row.get("document_date")
            items.append(
                SelfMaterialItem(
                    code=str(row.get("code") or ""),
                    name=str(row.get("name") or ""),
                    section=str(section.get("key") or ""),
                    section_label=str(section.get("label") or ""),
                    required=bool(entry.required),
                    status=str(row.get("status") or ""),
                    status_label=str(row.get("status_label") or ""),
                    provider=provider,
                    visibility=visibility,
                    document_date=(
                        document_date.isoformat()
                        if isinstance(document_date, date)
                        else (str(document_date) if document_date else None)
                    ),
                )
            )
    return items


async def _next_stage(
    *,
    db: AsyncSession,
    profile: MemberProfile,
    stage: MemberStage,
    rank: int | None,
    records: list[dict[str, Any]],
    today: date,
) -> SelfNextStage | None:
    """下一阶段的时限与材料缺口；只提示，不代替组织决定。"""
    if rank is None or rank + 1 >= len(DEVELOPMENT_PATH):
        return None
    target = DEVELOPMENT_PATH[rank + 1]
    rules = load_stage_rules()
    rule = rules.get_rule(stage, target)
    if rule is None:
        return None

    tenant_id = str(profile.tenant_id)
    from_application = (
        stage is MemberStage.APPLICANT and target is MemberStage.ACTIVIST
    )
    anchor = (
        await _application_date(db, tenant_id, str(profile.id))
        if from_application
        else profile.stage_joined_on
    )
    has_gap = bool(rule.min_days or rule.min_months)
    earliest = (
        rules.earliest_transition_date(anchor, rule) if has_gap and anchor else None
    )
    days_remaining = (earliest - today).days if earliest else None

    approved_types = {
        str(item.get("material_type") or "")
        for item in records
        if item.get("review_status") == "approved"
        and item.get("source") == "development"
    }
    missing = [name for name in rule.required_materials if name not in approved_types]

    if not has_gap:
        message = "本阶段没有固定间隔要求，材料齐全并经组织程序后可办理。"
    elif earliest is None:
        message = "入党申请书缺少落款日期，暂时无法核算“申请满 6 个月”，请联系支部补录。"
    elif days_remaining and days_remaining > 0:
        message = f"按规则最早可于 {earliest.isoformat()} 办理，还需 {days_remaining} 天。"
    else:
        message = (
            f"已满足时限要求（{rules.min_period_label(rule)}），"
            "材料齐全并经组织程序后可办理。"
        )
    if missing:
        message += f"另有 {len(missing)} 项材料尚未归档：" + "、".join(missing) + "。"

    return SelfNextStage(
        target_stage=target.value,
        target_label=STAGE_LABELS[target],
        min_period_label=rules.min_period_label(rule),
        earliest_on=earliest.isoformat() if earliest else None,
        days_remaining=days_remaining,
        required_materials=list(rule.required_materials),
        missing_materials=missing,
        message=message,
    )


async def build_self_progress(
    db: AsyncSession, user: User, profile: MemberProfile
) -> SelfDevelopmentProgress:
    """组装本人发展进度；所有读取都限制在本档案所属支部内。"""
    today = date.today()
    try:
        stage = MemberStage(profile.current_stage)
    except ValueError:  # 历史脏数据按申请人处理，不阻断查看
        stage = MemberStage.APPLICANT
    rules = load_stage_rules()
    rank = rules.development_rank(stage)

    dates = await _stage_dates(db, str(profile.tenant_id), str(profile.id))
    stages = _stages(profile, stage, rank, today, dates)

    records: list[dict[str, Any]] = []
    checklist: dict[str, Any] = {}
    engine = MemberDevelopment.for_profile_reader(db, user, profile)
    if engine.org_ids:
        records = await engine.list_materials(str(profile.id))
        checklist = await engine.archive_checklist(
            str(profile.id), records, profile=profile
        )

    materials = _material_items(checklist)
    # 统计只算"当前已进入的目录阶段"，否则申请人会看到 2/38 这种把未来阶段
    # 全算成缺项的数字，既误导也没有行动价值。
    active_rows = [
        row
        for section in checklist.get("sections", [])
        for row in section.get("items", [])
        if row.get("status") != STATUS_NOT_APPLICABLE
    ]
    notice = NOTICE
    if rank is None:
        notice = (
            f"当前档案阶段为「{STAGE_LABELS.get(stage, profile.current_stage)}」，"
            "不在常规发展链上，进度按组织处理结果为准。如需重新发展，请联系支部办理。"
        )

    return SelfDevelopmentProgress(
        profile_id=str(profile.id),
        name=profile.name,
        org_name=profile.org_name,
        current_stage=stage.value,
        current_stage_label=STAGE_LABELS.get(stage, profile.current_stage),
        stage_joined_on=profile.stage_joined_on.isoformat(),
        days_in_stage=(today - profile.stage_joined_on).days,
        stages=stages,
        materials=materials,
        next_stage=await _next_stage(
            db=db, profile=profile, stage=stage, rank=rank, records=records, today=today
        ),
        archived_count=sum(
            1 for row in active_rows if row.get("status") == STATUS_ARCHIVED
        ),
        missing_count=sum(1 for row in active_rows if row.get("status") == STATUS_MISSING),
        total_count=len(active_rows),
        notice=notice,
    )


__all__ = ["SELF_READABLE_KEYWORDS", "SELF_SUBMITTED_KEYWORDS", "build_self_progress"]
