"""受控的测试业务数据清理。

只允许平台管理员按记录编号逐条软删除，默认只预演；不提供批量删除、物理删除
或按名称模糊匹配。会议、个人材料和发展材料仍保留在数据库中，审计记录说明
清理原因，便于维护人员核对。
"""

from __future__ import annotations

from typing import Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.tenant import bypass_tenant_filter
from app.db.session import get_db
from app.deps import require_roles
from app.models.meeting import MeetingRecord
from app.models.member import MemberMaterial
from app.models.user import User, UserRole
from app.schemas.common import APIResponse
from app.schemas.school_business import Input
from app.services.identity_service import is_platform_admin

router = APIRouter()

RecordType = Literal["meeting", "personal_material", "development_material"]
RECORD_LABELS = {
    "meeting": "会议记录",
    "personal_material": "个人材料",
    "development_material": "发展材料",
}


class CleanupRequest(Input):
    record_type: RecordType
    record_id: str = Field(min_length=1, max_length=36)
    reason: str = Field(min_length=4, max_length=200)
    confirm: bool = False


def _record_kind(record: MeetingRecord | MemberMaterial) -> str:
    if isinstance(record, MeetingRecord):
        return "meeting"
    return (
        "personal_material" if (record.user_id or record.submission_key) else "development_material"
    )


def _record_view(record: MeetingRecord | MemberMaterial, record_type: str) -> dict:
    title = (
        record.title
        if isinstance(record, MeetingRecord)
        else (record.title or record.material_type or "未命名材料")
    )
    return {
        "id": str(record.id),
        "record_type": record_type,
        "record_type_label": RECORD_LABELS[record_type],
        "tenant_id": str(record.tenant_id),
        "title": title,
        "review_status": record.review_status,
        "archived": bool(getattr(record, "archived_at", None)),
        "created_at": record.created_at,
        "updated_at": record.updated_at,
        "is_deleted": bool(record.is_deleted),
    }


async def _load_record(
    db: AsyncSession, record_type: str, record_id: str, *, lock: bool = False
) -> MeetingRecord | MemberMaterial:
    model = MeetingRecord if record_type == "meeting" else MemberMaterial
    with bypass_tenant_filter():
        stmt = select(model).where(model.id == record_id)
        if lock:
            stmt = stmt.with_for_update()
        record = cast(
            MeetingRecord | MemberMaterial | None,
            (await db.execute(stmt)).scalar_one_or_none(),
        )
    if record is None:
        raise HTTPException(404, "记录不存在")
    if record.is_deleted:
        raise HTTPException(409, "记录已经清理，无需重复操作")
    actual_type = _record_kind(record)
    if actual_type != record_type:
        raise HTTPException(422, f"该编号不是{RECORD_LABELS[record_type]}，请核对记录类型")
    return record


async def _require_platform_admin(db: AsyncSession, user: User) -> None:
    if not await is_platform_admin(db, user):
        raise HTTPException(403, "仅平台管理员可以清理测试数据")


@router.post(
    "/admin/test-data-cleanup",
    response_model=APIResponse,
    summary="预演或确认清理测试业务数据",
)
async def cleanup_test_data(
    body: CleanupRequest,
    request: Request,
    user: User = Depends(require_roles(UserRole.SYSTEM_ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    """按编号软删除会议、个人材料或发展材料；默认只返回预览。"""
    await _require_platform_admin(db, user)
    record = await _load_record(db, body.record_type, body.record_id, lock=body.confirm)
    preview = _record_view(record, body.record_type)
    if not body.confirm:
        return APIResponse(data={"preview": True, "record": preview})

    record.is_deleted = True
    preview = _record_view(record, body.record_type)
    await write_audit(
        db,
        tenant_id=str(record.tenant_id),
        user_id=str(user.id),
        user_name=user.name,
        action="cleanup_test_data",
        resource_type=body.record_type,
        resource_id=str(record.id),
        request_id=getattr(request.state, "trace_id", "unknown")[:64],
        result="success",
        data_level="sensitive",
        old_value={"is_deleted": False},
        new_value={"is_deleted": True, "reason": body.reason.strip()},
    )
    await db.commit()
    return APIResponse(
        data={
            "preview": False,
            "record": preview,
            "message": f"已软删除{preview['record_type_label']}，并写入审计。",
        }
    )
