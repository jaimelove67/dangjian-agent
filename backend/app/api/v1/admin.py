"""当前租户的账号创建、持久配置和只追加审计日志。"""

from contextlib import nullcontext
from datetime import datetime
from typing import Any, Optional, cast

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.audit import audit_operation
from app.core.audit import ANONYMOUS_TENANT, AuditQuery, audit_view
from app.core.config import settings, tenant_config
from app.core.constants import DataLevel
from app.core.desensitization import mask_id_card
from app.core.security import Permission, hash_password
from app.core.tenant import bypass_tenant_filter
from app.core.timeutil import as_utc_naive
from app.db.session import get_db
from app.deps import require_permissions, require_roles
from app.models.audit import AuditLog
from app.models.member import MemberProfile
from app.models.org import OrgLeaderTerm, OrgUnit
from app.models.user import User, UserRole
from app.schemas.admin import (
    AccountCreated,
    AccountCreateRequest,
    AccountMemberOption,
    AccountOrgOption,
    AccountOrgType,
    BulkAccountReport,
    BulkAccountRow,
)
from app.schemas.auth import UserInfo
from app.schemas.common import APIResponse, ErrorCode
from app.services.audit_export import MAX_EXPORT_ROWS, build_audit_package
from app.services.bulk_account_service import (
    MAX_PROFILE_ROWS,
    VALID_ROLES,
    BulkSheetError,
    ProfileBrief,
    build_template,
    match_profile,
    read_rows,
)
from app.services.identity_service import (
    ROLE_ORG_TYPES,
    IdentityService,
    is_platform_admin,
    org_role_mismatch_message,
)
from app.services.org_scope import account_org_units as assignable_account_orgs

router = APIRouter()
_require_config = require_permissions(Permission.CONFIG_MANAGE)
_require_audit = require_permissions(Permission.AUDIT_QUERY)
_require_system_admin = require_roles(UserRole.SYSTEM_ADMIN)
_require_identity = require_permissions(Permission.IDENTITY_MANAGE)


@router.get(
    "/admin/org-units",
    response_model=APIResponse[list[AccountOrgOption]],
    summary="账号可分配的组织",
)
async def account_org_units(
    request: Request,
    tenant_id: Optional[str] = Query(
        None, max_length=36, description="跨租户开户仅平台系统管理员可用"
    ),
    user: User = Depends(_require_identity),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[list[AccountOrgOption]]:
    """平台管理员及本校账号管理员可获取授权范围内的有效组织选项。

    省略 ``tenant_id`` 时按登录租户返回，与开户接口默认口径一致；
    显式传入时先校验该租户确实归当前平台管辖，否则 403。
    """
    target = await IdentityService(db, user).tenant(tenant_id)
    organizations = await assignable_account_orgs(db, user, str(target.id))
    return APIResponse(
        data=[
            AccountOrgOption(
                id=str(org.id), name=org.name, org_type=cast(AccountOrgType, org.org_type)
            )
            for org in organizations
            if org.org_type in {"school", "department", "branch"}
        ],
        trace_id=getattr(request.state, "trace_id", None),
    )


@router.get(
    "/admin/member-candidates",
    response_model=APIResponse[list[AccountMemberOption]],
    summary="可开户的党员档案",
)
async def member_candidates(
    request: Request,
    tenant_id: Optional[str] = Query(
        None, max_length=36, description="跨租户开户仅平台系统管理员可用"
    ),
    user: User = Depends(_require_identity),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[list[AccountMemberOption]]:
    """列出尚未绑定登录账号的党员档案，供开户页直接选人。

    只回候选与定位信息，不含身份证号等档案内容；已关联账号的档案不再出现，
    避免"一个档案两个账号"。
    """
    target = await IdentityService(db, user).tenant(tenant_id)
    with bypass_tenant_filter():
        rows = (
            (
                await db.execute(
                    select(MemberProfile)
                    .where(
                        MemberProfile.tenant_id == str(target.id),
                        MemberProfile.user_id.is_(None),
                        MemberProfile.is_active.is_(True),
                        MemberProfile.is_deleted.is_(False),
                    )
                    .order_by(MemberProfile.org_name, MemberProfile.name)
                )
            )
            .scalars()
            .all()
        )
        # 现任负责人职务：开户页据此预选角色。任职记录只按姓名登记，
        # 同名同组织时以最后一条在任记录为准（当前数据模型没有 profile_id 关联）。
        leader_rows = (
            (
                await db.execute(
                    select(OrgLeaderTerm).where(
                        OrgLeaderTerm.tenant_id == str(target.id),
                        OrgLeaderTerm.is_primary.is_(True),
                        OrgLeaderTerm.ended_on.is_(None),
                        OrgLeaderTerm.is_deleted.is_(False),
                    )
                )
            )
            .scalars()
            .all()
        )
        leader_by_name = {row.name: row for row in leader_rows}
        org_names = {
            str(row.id): row.name
            for row in (
                await db.execute(
                    select(OrgUnit).where(
                        OrgUnit.tenant_id == str(target.id), OrgUnit.is_deleted.is_(False)
                    )
                )
            ).scalars()
        }
    return APIResponse(
        data=[
            AccountMemberOption(
                id=str(row.id),
                name=row.name,
                org_name=row.org_name,
                org_unit_id=str(row.org_unit_id) if row.org_unit_id else None,
                current_stage=row.current_stage,
                id_card_masked=mask_id_card(row.id_card_no) if row.id_card_no else None,
                leader_title=(
                    leader_by_name[row.name].title if row.name in leader_by_name else None
                ),
                leader_org_name=(
                    org_names.get(str(leader_by_name[row.name].org_unit_id))
                    if row.name in leader_by_name
                    else None
                ),
            )
            for row in rows
        ],
        trace_id=getattr(request.state, "trace_id", None),
    )


@router.post(
    "/admin/users",
    response_model=APIResponse[AccountCreated],
    status_code=201,
    summary="创建登录账号",
)
async def create_account(
    body: AccountCreateRequest,
    request: Request,
    tenant_id: Optional[str] = Query(
        None, max_length=36, description="跨租户开户仅平台系统管理员可用"
    ),
    user: User = Depends(_require_identity),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[AccountCreated]:
    """创建账号，并在同一事务内记录不含密码的审计日志。

    租户口径与组织目录保持一致：显式传入 tenant_id 时按平台管理员的跨租户授权校验归属，
    省略时落在当前登录租户，不改变既有行为；跨租户检索需绕过自动租户过滤。
    """
    target = str((await IdentityService(db, user).tenant(tenant_id)).id)
    if user.role != UserRole.SYSTEM_ADMIN and body.role == UserRole.SYSTEM_ADMIN:
        raise HTTPException(403, "学校管理员不能创建平台管理员账号")
    with bypass_tenant_filter():
        # 指定党员档案时，人员的姓名与归属以档案为准：名册才是组织关系的事实来源，
        # 开户表单里的同名/同组织输入只用于未选档案的手工开户。
        profile: MemberProfile | None = None
        if body.member_id:
            profile = (
                await db.execute(
                    select(MemberProfile)
                    .where(
                        MemberProfile.id == body.member_id,
                        MemberProfile.tenant_id == target,
                        MemberProfile.is_active.is_(True),
                        MemberProfile.is_deleted.is_(False),
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if profile is None:
                raise HTTPException(status_code=404, detail="党员档案不存在或已停用")
            if profile.user_id:
                raise HTTPException(status_code=409, detail="该党员档案已关联其他账号")
        # 普通党员/申请人以本人档案所在支部为账号组织；管理账号的管理组织与
        # 本人档案支部相互独立，不能再用档案组织覆盖学校/院系授权范围。
        if profile is not None and body.role in {UserRole.MEMBER, UserRole.APPLICANT}:
            effective_org_id = str(profile.org_unit_id) if profile.org_unit_id else body.org_unit_id
        else:
            effective_org_id = body.org_unit_id
        organization: OrgUnit | None = None
        if effective_org_id:
            organization = (
                await db.execute(
                    select(OrgUnit)
                    .where(
                        OrgUnit.id == effective_org_id,
                        OrgUnit.tenant_id == target,
                        OrgUnit.is_deleted.is_(False),
                        OrgUnit.org_type.in_(["school", "department", "branch"]),
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if organization is None:
                raise HTTPException(status_code=403, detail="请选择当前租户内的有效组织")
        # 系统管理员是平台/租户级账号，不绑定学校组织；其余角色必须落在组织上。
        if organization is None and body.role != UserRole.SYSTEM_ADMIN:
            raise HTTPException(status_code=403, detail="请选择当前租户内的有效组织")
        if organization is not None:
            expected_types = ROLE_ORG_TYPES.get(body.role)
            if expected_types and organization.org_type not in expected_types:
                raise HTTPException(
                    status_code=422, detail=org_role_mismatch_message(body.role)
                )

        # 开户表单填写了登录账号时以表单为准；仅在未填写时用档案身份证号补位，
        # 兼顾学校用身份证登录的习惯与新增账号页明确填写的账号。
        username = body.username or (
            profile.id_card_no if profile is not None and profile.id_card_no else ""
        )
        if not username:
            raise HTTPException(
                status_code=422, detail="请填写登录账号，或选择已登记身份证号的党员档案"
            )
        existing = (
            await db.execute(
                select(User.id).where(User.tenant_id == target, User.username == username)
            )
        ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="用户名不可用，请更换后重试")

    account = User(
        tenant_id=target,
        username=username,
        name=profile.name if profile is not None else body.name,
        password_hash=await run_in_threadpool(hash_password, body.password.get_secret_value()),
        role=body.role,
        org_unit_id=str(organization.id) if organization is not None else None,
        is_active=True,
    )
    db.add(account)
    try:
        await db.flush()
    except IntegrityError as exc:
        # 用户名全局唯一；同时处理跨租户重名与并发创建，不泄露已有账号归属。
        await db.rollback()
        raise HTTPException(status_code=409, detail="用户名不可用，请更换后重试") from exc
    if profile is not None:
        # 建号即关联：档案与账号在同一事务内绑定，避免"账号建了但档案还空着"。
        profile.user_id = str(account.id)
        await db.flush()
    await audit_operation(
        db,
        request,
        user,
        action="create",
        resource_type="user",
        resource_id=str(account.id),
        new_value={
            "role": account.role.value,
            "org_unit_id": account.org_unit_id,
            **({"member_profile_id": str(profile.id)} if profile is not None else {}),
        },
    )
    await db.commit()
    return APIResponse(
        data=AccountCreated(
            **UserInfo.from_user(account).model_dump(),
            org_name=organization.name if organization is not None else "",
        ),
        trace_id=getattr(request.state, "trace_id", None),
    )


def _http_detail_text(exc: HTTPException) -> str:
    """把单条开户抛出的 detail 折叠成一行可读说明。"""
    detail = exc.detail
    if isinstance(detail, dict):
        return str(detail.get("message") or detail)
    return str(detail)[:200]


@router.get(
    "/admin/users/bulk/template",
    summary="下载批量开户清单模板",
    response_class=Response,
)
async def download_bulk_account_template(
    user: User = Depends(_require_identity),
) -> Response:
    """模板含「账号清单」与「填写说明」两个工作表，与上传解析口径同源。"""
    content = await run_in_threadpool(build_template)
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="bulk-accounts-template.xlsx"'
        },
    )


@router.post(
    "/admin/users/bulk",
    response_model=APIResponse[BulkAccountReport],
    summary="按名单批量开通账号",
)
async def bulk_create_accounts(
    request: Request,
    file: UploadFile = File(..., description="按模板填写的 .xlsx"),
    default_password: str = Form(
        "", description="清单未填写初始密码时使用的统一初始密码"
    ),
    dry_run: bool = Form(True, description="true 只预检不建号"),
    tenant_id: Optional[str] = Query(
        None, max_length=36, description="跨租户开户仅平台系统管理员可用"
    ),
    user: User = Depends(_require_identity),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[BulkAccountReport]:
    """按名单逐行开通本人账号，并逐行返回结果。

    逐行复用单条开户端点：组织归属、角色-组织匹配、姓名以档案为准、建号即绑定
    档案、审计日志等口径与「新增账号」完全一致；某一行失败只影响该行，
    已成功的行已在各自事务中提交，可直接修正清单后重跑（幂等跳过已有账号）。
    """
    content = await file.read(settings.MAX_UPLOAD_SIZE + 1)
    if len(content) > settings.MAX_UPLOAD_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                f"文件大小超过限制（最大 {settings.MAX_UPLOAD_SIZE // 1024 // 1024}MB）"
            ),
        )
    if not content:
        raise HTTPException(status_code=422, detail="文件为空，请选择填好的清单")

    try:
        entries = await run_in_threadpool(read_rows, content)
    except BulkSheetError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": ErrorCode.BUSINESS_ERROR, "message": str(exc)},
        ) from exc

    target = str((await IdentityService(db, user).tenant(tenant_id)).id)
    # 档案与已占用账号各读一次：逐行匹配只做内存比较，避免 N 次查询。
    with bypass_tenant_filter():
        records = (
            await db.execute(
                select(
                    MemberProfile.id,
                    MemberProfile.name,
                    MemberProfile.current_stage,
                    MemberProfile.user_id,
                    MemberProfile.id_card_no,
                    OrgUnit.name,
                )
                .join(OrgUnit, OrgUnit.id == MemberProfile.org_unit_id, isouter=True)
                .where(
                    MemberProfile.tenant_id == target,
                    MemberProfile.is_active.is_(True),
                    MemberProfile.is_deleted.is_(False),
                )
                .limit(MAX_PROFILE_ROWS + 1)
            )
        ).all()
        taken = {
            str(row[0])
            for row in (
                await db.execute(select(User.username).where(User.tenant_id == target))
            ).all()
        }
    if len(records) > MAX_PROFILE_ROWS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"本租户档案超过 {MAX_PROFILE_ROWS} 条，批量开户按下标全量匹配过慢："
                "请先在「党员档案」按支部筛选导出名单再分批开户"
            ),
        )
    profiles = [
        ProfileBrief(
            id=str(row[0]),
            name=str(row[1] or ""),
            org_name=str(row[5] or ""),
            stage=str(row[2] or ""),
            user_id=str(row[3] or ""),
        )
        for row in records
    ]
    id_cards = {str(row[0]): str(row[4] or "") for row in records}

    report_rows: list[BulkAccountRow] = []
    created = skipped = failed = 0
    seen: dict[str, int] = {}
    for item in entries:
        entry = BulkAccountRow(
            row_no=item.row_no,
            name=item.name,
            org=item.org,
            username=item.username,
            role=item.role,
            status="失败",
        )

        def reject(message: str) -> None:
            entry.detail = message
            report_rows.append(entry)

        if not item.name:
            reject("姓名为空")
            failed += 1
            continue
        if item.role and item.role not in VALID_ROLES:
            reject(f"角色只能是 {'/'.join(sorted(VALID_ROLES))}，收到「{item.role}」")
            failed += 1
            continue
        if item.username and any(ch.isspace() for ch in item.username):
            reject("登录账号不能包含空白字符")
            failed += 1
            continue
        if item.username and item.username in seen:
            reject(f"与第 {seen[item.username]} 行的登录账号重复")
            failed += 1
            continue
        if item.username:
            seen[item.username] = item.row_no

        password = item.password or default_password
        if not password:
            reject("没有初始密码：请在清单填写，或在页面上设置统一初始密码")
            failed += 1
            continue
        if not 8 <= len(password) <= 72:
            reject("初始密码须 8–72 位")
            failed += 1
            continue

        profile, problem = match_profile(item, profiles)
        if problem or profile is None:
            reject(problem or "匹配档案失败")
            failed += 1
            continue
        # 逐行回带档案阶段：角色只有 member/applicant，积极分子等身份必须靠阶段表达。
        entry.member_profile_stage = profile.stage
        if profile.user_id:
            entry.status = "已存在跳过"
            entry.detail = "档案已关联账号，无需重复开通"
            report_rows.append(entry)
            skipped += 1
            continue

        role = item.role or ("applicant" if profile.stage == "applicant" else "member")
        entry.role = role
        username = item.username or id_cards.get(profile.id, "")
        if not username:
            reject("档案未登记身份证号：请在「登录账号」列填写学号或工号")
            failed += 1
            continue
        entry.username = username
        if username in taken:
            reject("登录账号已被占用：请更换，或留空改用身份证号")
            failed += 1
            continue

        if dry_run:
            entry.status = "预检通过"
            entry.detail = profile.org_name
            report_rows.append(entry)
            continue
        try:
            await create_account(
                body=AccountCreateRequest(
                    username=username,
                    name=profile.name,
                    password=password,
                    role=UserRole(role),
                    member_id=profile.id,
                ),
                request=request,
                tenant_id=tenant_id,
                user=user,
                db=db,
            )
        except HTTPException as exc:
            entry.detail = _http_detail_text(exc)
            failed += 1
        else:
            entry.status = "已创建"
            entry.detail = profile.org_name
            created += 1
            taken.add(username)
        report_rows.append(entry)

    return APIResponse(
        data=BulkAccountReport(
            total=len(entries),
            created=created,
            skipped=skipped,
            failed=failed,
            dry_run=dry_run,
            rows=report_rows,
        ),
        trace_id=getattr(request.state, "trace_id", None),
    )


class TenantSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    retrieval_top_k: Optional[int] = Field(None, ge=1, le=50)
    rerank_top_k: Optional[int] = Field(None, ge=1, le=50)
    no_evidence_threshold: Optional[float] = Field(None, ge=0.05, le=1)
    exclude_expired_by_default: Optional[bool] = None
    activist_training_days: Optional[int] = Field(None, ge=1, le=3650)
    probationary_period_days: Optional[int] = Field(None, ge=1, le=3650)


@router.get("/admin/config", response_model=APIResponse[dict], summary="租户有效配置")
async def read_config(
    request: Request, user: User = Depends(_require_config), db: AsyncSession = Depends(get_db)
) -> APIResponse[dict[str, Any]]:
    await tenant_config.load(db, str(user.tenant_id))
    return APIResponse(
        data={
            key: tenant_config.get(str(user.tenant_id), key) for key in TenantSettings.model_fields
        },
        trace_id=getattr(request.state, "trace_id", None),
    )


@router.patch("/admin/config", response_model=APIResponse[dict], summary="保存租户配置")
async def update_config(
    body: TenantSettings,
    request: Request,
    user: User = Depends(_require_config),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict[str, Any]]:
    values = body.model_dump(exclude_unset=True)
    if not values or any(value is None for value in values.values()):
        raise HTTPException(status_code=422, detail="必须提供非空配置值")
    old = {key: tenant_config.get(str(user.tenant_id), key) for key in values}
    try:
        await tenant_config.save(db, str(user.tenant_id), values)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await audit_operation(
        db,
        request,
        user,
        action="update",
        resource_type="tenant_config",
        resource_id=str(user.tenant_id),
        old_value=old,
        new_value=values,
    )
    await db.commit()
    return await read_config(request, user, db)


async def _audit_filters(
    action: Optional[str] = Query(None, max_length=50, description="按动作筛选"),
    resource_type: Optional[str] = Query(None, max_length=50, description="按对象类型筛选"),
    user_id: Optional[str] = Query(None, max_length=36, description="按操作人编号筛选"),
    resource_id: Optional[str] = Query(None, max_length=200, description="按对象编号筛选"),
    data_level: Optional[DataLevel] = Query(None, description="按数据级别筛选"),
    result: Optional[str] = Query(
        None, pattern="^(success|failed|denied)$", description="按结果筛选"
    ),
    anonymous: bool = Query(False, description="仅平台系统管理员：查询未登录 / 匿名事件"),
    tenant_id: Optional[str] = Query(
        None, max_length=36, description="查看其他租户仅平台管理员可用"
    ),
    start_at: Optional[datetime] = Query(None, description="起始时间（含）"),
    end_at: Optional[datetime] = Query(None, description="结束时间（含）"),
    user: User = Depends(_require_audit),
    db: AsyncSession = Depends(get_db),
) -> AuditQuery:
    """审计筛选条件：时间口径、匿名分支与租户边界收口在一处，查询与导出共用"""
    start = as_utc_naive(start_at)
    end = as_utc_naive(end_at)
    if start and end and start > end:
        raise HTTPException(422, "开始时间不能晚于结束时间")
    if anonymous:
        if tenant_id:
            raise HTTPException(422, "匿名事件查询不能与按租户检索同时使用")
        if not await is_platform_admin(db, user):
            raise HTTPException(403, "匿名认证审计仅供真实平台系统管理员查询")
        return AuditQuery(
            tenant_id=ANONYMOUS_TENANT,
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            data_level=data_level.value if data_level else None,
            result=result,
            start_at=start,
            end_at=end,
        )
    # 显式指定租户才走身份管理口径（校验租户存在且仅平台管理员可用）；未指定沿用本人租户，
    # 避免改变既有查询行为。
    effective = (
        str((await IdentityService(db, user).tenant(tenant_id)).id)
        if tenant_id
        else str(user.tenant_id)
    )
    return AuditQuery(
        tenant_id=effective,
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        data_level=data_level.value if data_level else None,
        result=result,
        start_at=start,
        end_at=end,
    )


@router.get("/admin/audit-logs", response_model=APIResponse[dict], summary="审计日志查询")
async def read_audit_logs(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(40, ge=1, le=100),
    query: AuditQuery = Depends(_audit_filters),
    user: User = Depends(_require_audit),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict[str, Any]]:
    """按筛选条件分页查询审计日志；跨租户与匿名事件仅平台管理员可用。"""
    # _audit_filters 已核实平台归属；保留查询中的目标租户条件，避免再叠加操作者租户。
    with bypass_tenant_filter() if query.tenant_id != str(user.tenant_id) else nullcontext():
        total = (await db.execute(query.count_statement())).scalar_one()
        rows = (
            (await db.execute(query.statement().offset((page - 1) * page_size).limit(page_size)))
            .scalars()
            .all()
        )
    return APIResponse(
        data={
            "items": [audit_view(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
            "scope_note": query.scope_note(),
        },
        trace_id=getattr(request.state, "trace_id", None),
    )


@router.get(
    "/admin/audit-logs/export",
    response_model=None,
    summary="导出审计日志（对账包）",
    description=(
        "按当前筛选导出审计对账包：台账 CSV + 导出说明 + manifest（含筛选口径 / 条数 / 导出人）；"
        "导出动作写入审计，超出行数上限时提示分批导出。"
    ),
)
async def export_audit_logs(
    request: Request,
    query: AuditQuery = Depends(_audit_filters),
    user: User = Depends(_require_audit),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """导出对账包：台账按时间正序（对账按时间轴读），页面列表按最新在前。"""
    with bypass_tenant_filter() if query.tenant_id != str(user.tenant_id) else nullcontext():
        total = (await db.execute(query.count_statement())).scalar_one()
        if total > MAX_EXPORT_ROWS:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail={
                    "code": ErrorCode.BUSINESS_ERROR,
                    "message": (
                        f"当前条件共 {total} 条，超过单次导出上限 {MAX_EXPORT_ROWS} 条："
                        "请缩小时间范围或按动作 / 对象分批导出，避免生成打不开的大文件。"
                    ),
                },
            )
        rows = (
            (
                await db.execute(
                    query.statement()
                    .order_by(None)
                    .order_by(AuditLog.created_at.asc())
                    .limit(MAX_EXPORT_ROWS)
                )
            )
            .scalars()
            .all()
        )
    scope_note = query.scope_note()
    content = build_audit_package(
        rows,
        scope_note=scope_note,
        exported_by=f"{user.name}（{user.username}）",
    )
    # 审计内容可能含敏感操作明细，导出按 sensitive 落审计（导出本身也要可追溯）
    await audit_operation(
        db,
        request,
        user,
        action="export",
        resource_type="audit_log",
        data_level="sensitive",
        new_value={"rows": len(rows), "scope": scope_note},
    )
    await db.commit()
    return Response(
        content=content,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="audit-logs.zip"',
            "Cache-Control": "no-store",
        },
    )
