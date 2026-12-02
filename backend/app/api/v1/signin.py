"""活动扫码签到 API。

两条线：
- ``/signin/c/{code}`` 扫码页：活动信息与名单公开可读，**提交签到必须登录**，身份
  由登录令牌决定（姓名、participant_id 一律后端反查，不采信前端）；
- ``/signin/m/{meeting_id}`` 需登录，生成/更换/结束签到码并查看名单。

动态码：二维码内容 = 页面地址 + ``?k=<签名>``，签名由 ``HMAC(SECRET_KEY, code:时间窗)``
得出，每 60 秒换一次，服务端允许前后各一个窗口的误差。码值本身不变，因此大屏只需
重绘签名，不必重建码表。

**不写回 meeting_records**：会议记录带 revision/review_status，签到回写会让已审核
纪要失效，签到只落在 meeting_signins，读取时按 meeting_id 聚合。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import datetime
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.audit import audit_operation
from app.core.cn_time import iso_cn, now_utc
from app.core.config import settings
from app.core.security import Permission
from app.db.session import get_db
from app.deps import get_current_user, require_permissions, require_roles
from app.models.meeting import MeetingRecord
from app.models.meeting_signin import (
    MeetingAttendanceMark,
    MeetingSignin,
    MeetingSigninCode,
)
from app.models.member import MemberProfile
from app.models.org import OrgUnit
from app.models.user import User, UserRole
from app.schemas.common import APIResponse
from app.services.org_scope import accessible_org_units
from app.services.signin_ledger import (
    STATUS_LABELS,
    build_ledger,
    expected_of,
    ledger_csv,
    ledger_filename,
    roster_of,
)

router = APIRouter()

_query = require_permissions(Permission.MEETING_QUERY)
_manage = require_permissions(Permission.MEETING_MANAGE)
# 与会议登记同口径：支部会议由支部书记/组织委员操作。
_operator = require_roles(UserRole.BRANCH_SECRETARY, UserRole.ORGANIZER)

# 去掉 0/O/1/I 等易混字符，便于打印和手输
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LENGTH = 6
WINDOW_SECONDS = 60
WINDOW_TOLERANCE = 1


# ==================== 时间 ====================
# 口径统一放在 app.core.cn_time：签到、台账、出勤统计三处共用同一实现。
def _now_utc() -> datetime:
    return now_utc()


def _iso_cn(value: datetime) -> str:
    return iso_cn(value) or ""


# ==================== 动态签名 ====================
def _secret() -> bytes:
    raw = (getattr(settings, "SIGNIN_SECRET", "") or settings.SECRET_KEY or "").strip()
    if not raw:  # 兜底：极少数未配置密钥的环境也不至于退化成固定值
        raw = "party-agent-signin"
    return raw.encode("utf-8")


def signin_token(code: str, window: int | None = None) -> str:
    """按 60 秒时间窗计算 6 位动态签名（小写十六进制）。"""
    slot = int(time.time() // WINDOW_SECONDS) if window is None else int(window)
    payload = f"{code.strip().upper()}:{slot}".encode("utf-8")
    return hmac.new(_secret(), payload, hashlib.sha256).hexdigest()[:6]


def token_valid(code: str, token: str) -> bool:
    """允许前后各一个窗口，容忍投影与手机之间的时间差。"""
    if not token:
        return False
    slot = int(time.time() // WINDOW_SECONDS)
    candidate = token.strip().lower()
    for offset in range(-WINDOW_TOLERANCE, WINDOW_TOLERANCE + 1):
        if hmac.compare_digest(signin_token(code, slot + offset), candidate):
            return True
    return False


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "")[:64]


# ==================== 查询辅助 ====================
async def _code_row(db: AsyncSession, code: str) -> MeetingSigninCode:
    row = (
        await db.execute(
            select(MeetingSigninCode).where(
                MeetingSigninCode.code == code.strip().upper(),
                MeetingSigninCode.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="签到码无效或已更换，请扫现场最新二维码")
    return row


async def _meeting_row(db: AsyncSession, meeting_id: str) -> MeetingRecord:
    row = (
        await db.execute(
            select(MeetingRecord).where(
                MeetingRecord.id == meeting_id, MeetingRecord.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="活动不存在或已删除")
    return row


async def _manage_meeting(db: AsyncSession, meeting_id: str, user: User) -> MeetingRecord:
    """支部端一律按“本租户 + 本人可见组织”取会议，越界一律 404，不暴露存在性。

    只按 id 取会让任一持有会议权限的账号读到别支部、甚至别校的活动与签到名单。
    """
    row = (
        await db.execute(
            select(MeetingRecord).where(
                MeetingRecord.id == meeting_id,
                MeetingRecord.tenant_id == str(user.tenant_id),
                MeetingRecord.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="活动不存在或已删除")
    org_ids = {str(org.id) for org in await accessible_org_units(db, user)}
    if str(row.org_unit_id) not in org_ids:
        raise HTTPException(status_code=404, detail="活动不存在或已删除")
    return row


async def _org_name(db: AsyncSession, org_unit_id: str) -> str:
    if not org_unit_id:
        return ""
    name = (
        await db.execute(select(OrgUnit.name).where(OrgUnit.id == org_unit_id))
    ).scalar_one_or_none()
    return name or ""


async def _signed_count(db: AsyncSession, meeting_id: str) -> int:
    return int(
        (
            await db.execute(
                select(func.count(MeetingSignin.id)).where(
                    MeetingSignin.meeting_id == meeting_id,
                    MeetingSignin.is_deleted.is_(False),
                )
            )
        ).scalar_one()
        or 0
    )


def _expected(meeting: MeetingRecord) -> int:
    return expected_of(meeting)


def _roster(meeting: MeetingRecord) -> list[dict[str, str]]:
    """应到名单：只暴露 participant_id 与姓名，供扫码端点选本人。

    名单解析统一在 signin_ledger，台账、出勤统计与签到页共用同一口径。
    """
    return roster_of(meeting)


async def _signed_rows(db: AsyncSession, meeting_id: str) -> list[MeetingSignin]:
    return list(
        (
            await db.execute(
                select(MeetingSignin)
                .where(
                    MeetingSignin.meeting_id == meeting_id,
                    MeetingSignin.is_deleted.is_(False),
                )
                .order_by(MeetingSignin.signed_at.asc())
            )
        )
        .scalars()
        .all()
    )


async def _self_identity(
    db: AsyncSession, user: User
) -> tuple[MemberProfile | None, str]:
    """登录账号 → 党员档案。姓名以档案为准，没有档案时退回账号姓名。"""
    profile = (
        await db.execute(
            select(MemberProfile).where(
                MemberProfile.user_id == user.id,
                MemberProfile.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    name = (profile.name if profile is not None else user.name) or ""
    return profile, name.strip()


def _match_roster(
    roster: list[dict[str, str]], profile: MemberProfile | None, name: str
) -> dict[str, str] | None:
    """把登录人落到应到名单：先按档案 id，再按姓名。两条都不中即视为列席。"""
    if profile is not None:
        for item in roster:
            if item["participant_id"] == profile.id:
                return item
    for item in roster:
        if item["name"] == name:
            return item
    return None


async def _self_payload(
    db: AsyncSession, meeting: MeetingRecord, user: User
) -> dict[str, Any]:
    """当前登录人在本场活动的签到状态；只返回本人，不暴露他人。"""
    profile, name = await _self_identity(db, user)
    matched = _match_roster(_roster(meeting), profile, name)
    record = (
        await db.execute(
            select(MeetingSignin)
            .where(
                MeetingSignin.meeting_id == meeting.id,
                MeetingSignin.user_id == user.id,
                MeetingSignin.is_deleted.is_(False),
            )
            .order_by(MeetingSignin.signed_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return {
        "user_id": user.id,
        "username": user.username,
        "name": matched["name"] if matched else name,
        "profile_id": profile.id if profile is not None else "",
        "participant_id": matched["participant_id"] if matched else "",
        "in_roster": matched is not None,
        "signed": record is not None,
        "signed_at": _iso_cn(record.signed_at) if record is not None else None,
    }


async def _public_payload(db: AsyncSession, code_row: MeetingSigninCode) -> dict[str, Any]:
    meeting = await _meeting_row(db, code_row.meeting_id)
    rows = await _signed_rows(db, meeting.id)
    signed_ids = {row.participant_id for row in rows if row.participant_id}
    signed_names = {row.name for row in rows}
    roster = [
        {**item, "signed": item["participant_id"] in signed_ids or item["name"] in signed_names}
        for item in _roster(meeting)
    ]
    return {
        "code": code_row.code,
        "enabled": bool(code_row.enabled) and code_row.closed_at is None,
        "closed_at": code_row.closed_at.isoformat() if code_row.closed_at else None,
        "meeting": {
            "id": meeting.id,
            "title": meeting.title,
            "activity_type": meeting.activity_type,
            "scheduled_on": meeting.scheduled_on.isoformat() if meeting.scheduled_on else None,
            "held_on": meeting.held_on.isoformat() if meeting.held_on else None,
            "org_name": await _org_name(db, meeting.org_unit_id),
            "host": meeting.host,
        },
        "roster": roster,
        "signed": len(rows),
        "roster_signed": sum(1 for item in roster if item["signed"]),
        "expected": _expected(meeting),
    }


# ==================== 公开端点（扫码端） ====================
@router.get("/signin/c/{code}", response_model=APIResponse[dict])
async def read_signin(code: str, db: AsyncSession = Depends(get_db)) -> APIResponse[dict]:
    """扫码落地页数据：活动信息 + 当前签到人数。"""
    row = await _code_row(db, code)
    return APIResponse(data=await _public_payload(db, row))


@router.get("/signin/c/{code}/token", response_model=APIResponse[dict])
async def read_token(code: str, db: AsyncSession = Depends(get_db)) -> APIResponse[dict]:
    """大屏轮询：返回当前动态签名与剩余有效秒数。"""
    row = await _code_row(db, code)
    payload = await _public_payload(db, row)
    now = time.time()
    payload.update(
        {
            "k": signin_token(row.code),
            "window": WINDOW_SECONDS,
            "expires_in": int(WINDOW_SECONDS - (now % WINDOW_SECONDS)),
        }
    )
    return APIResponse(data=payload)


@router.get("/signin/c/{code}/me", response_model=APIResponse[dict])
async def read_self(
    code: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> APIResponse[dict]:
    """扫码人身份：登录后才可读，返回本人姓名与本场签到状态。"""
    row = await _code_row(db, code)
    meeting = await _meeting_row(db, row.meeting_id)
    payload = await _public_payload(db, row)
    payload["self"] = await _self_payload(db, meeting, user)
    return APIResponse(data=payload)


class SigninSubmit(BaseModel):
    k: str = Field(default="", max_length=16, description="动态签名，扫码链接中的 k")


@router.post("/signin/c/{code}", response_model=APIResponse[dict])
async def submit_signin(
    code: str,
    body: SigninSubmit,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> APIResponse[dict]:
    """提交签到。必须登录：姓名与应到成员由登录身份反查，前端传什么都不采信。"""
    row = await _code_row(db, code)
    if not row.enabled or row.closed_at is not None:
        raise HTTPException(status_code=409, detail="本次签到已结束")
    if not token_valid(row.code, body.k):
        raise HTTPException(status_code=410, detail="二维码已过期，请扫大屏当前显示的二维码")

    meeting = await _meeting_row(db, row.meeting_id)
    profile, name = await _self_identity(db, user)
    matched = _match_roster(_roster(meeting), profile, name)
    if not name:
        raise HTTPException(status_code=422, detail="当前账号缺少姓名，请联系管理员补全")
    participant_id = matched["participant_id"] if matched is not None else ""
    if matched is not None:
        name = matched["name"]

    existing = (
        await db.execute(
            select(MeetingSignin)
            .where(
                MeetingSignin.meeting_id == row.meeting_id,
                MeetingSignin.user_id == user.id,
                MeetingSignin.is_deleted.is_(False),
            )
            .order_by(MeetingSignin.signed_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return APIResponse(
            data={
                "duplicated": True,
                "name": existing.name,
                "signed_at": _iso_cn(existing.signed_at),
                "in_roster": bool(existing.participant_id),
                "signed": await _signed_count(db, row.meeting_id),
                "message": "你已经签过到了",
            }
        )

    record = MeetingSignin(
        tenant_id=row.tenant_id,
        meeting_id=row.meeting_id,
        code=row.code,
        participant_id=participant_id,
        user_id=user.id,
        name=name,
        phone_tail="",
        org_name=(profile.org_name if profile is not None else "") or "",
        signed_at=_now_utc(),
        client_ip=_client_ip(request),
        device=(request.headers.get("user-agent", "") or "")[:200],
        source="qr",
    )
    db.add(record)
    await db.commit()

    return APIResponse(
        data={
            "duplicated": False,
            "name": record.name,
            "signed_at": _iso_cn(record.signed_at),
            "in_roster": bool(participant_id),
            "signed": await _signed_count(db, row.meeting_id),
            "message": "签到成功" if participant_id else "已按列席登记",
        }
    )


# ==================== 管理端点（支部端） ====================
async def _ensure_code(
    db: AsyncSession, meeting: MeetingRecord, user: User
) -> MeetingSigninCode:
    row = (
        await db.execute(
            select(MeetingSigninCode).where(
                MeetingSigninCode.meeting_id == meeting.id,
                MeetingSigninCode.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if row is not None:
        return row

    for _ in range(8):
        candidate = new_code()
        clash = (
            await db.execute(
                select(MeetingSigninCode.id).where(MeetingSigninCode.code == candidate)
            )
        ).scalar_one_or_none()
        if clash is None:
            row = MeetingSigninCode(
                tenant_id=meeting.tenant_id,
                meeting_id=meeting.id,
                code=candidate,
                enabled=True,
                created_by=user.id,
                note="",
            )
            db.add(row)
            await db.commit()
            return row
    raise HTTPException(status_code=500, detail="签到码生成失败，请稍后重试")


async def _admin_payload(db: AsyncSession, meeting: MeetingRecord, row: MeetingSigninCode) -> dict:
    rows = (
        (
            await db.execute(
                select(MeetingSignin)
                .where(
                    MeetingSignin.meeting_id == meeting.id,
                    MeetingSignin.is_deleted.is_(False),
                )
                .order_by(MeetingSignin.signed_at.asc())
            )
        )
        .scalars()
        .all()
    )
    roster = _roster(meeting)
    signed_ids = {item.participant_id for item in rows if item.participant_id}
    signed_names = {item.name for item in rows}
    missing = [
        item["name"]
        for item in roster
        if item["participant_id"] not in signed_ids and item["name"] not in signed_names
    ]
    return {
        "code": row.code,
        "enabled": bool(row.enabled) and row.closed_at is None,
        "closed_at": row.closed_at.isoformat() if row.closed_at else None,
        "meeting_id": meeting.id,
        "title": meeting.title,
        "scheduled_on": meeting.scheduled_on.isoformat() if meeting.scheduled_on else None,
        "signed": len(rows),
        "roster_signed": len(roster) - len(missing),
        "expected": _expected(meeting),
        "missing": missing,
        "signins": [
            {
                "id": item.id,
                "participant_id": item.participant_id,
                "name": item.name,
                "phone_tail": item.phone_tail,
                "org_name": item.org_name,
                "signed_at": _iso_cn(item.signed_at),
                "source": item.source,
            }
            for item in rows
        ],
    }


@router.get(
    "/signin/m/{meeting_id}",
    response_model=APIResponse[dict],
    dependencies=[Depends(_manage), Depends(_operator)],
)
async def read_meeting_code(
    meeting_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(_manage)
) -> APIResponse[dict]:
    """取活动签到码；首次访问自动生成。"""
    meeting = await _manage_meeting(db, meeting_id, user)
    row = await _ensure_code(db, meeting, user)
    return APIResponse(data=await _admin_payload(db, meeting, row))


@router.post(
    "/signin/m/{meeting_id}/reset",
    response_model=APIResponse[dict],
    dependencies=[Depends(_manage), Depends(_operator)],
)
async def reset_meeting_code(
    meeting_id: str, request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(_manage)
) -> APIResponse[dict]:
    """换码：旧码立即失效（码被外传时使用），已签到记录保留。"""
    meeting = await _manage_meeting(db, meeting_id, user)
    row = await _ensure_code(db, meeting, user)
    for _ in range(8):
        candidate = new_code()
        clash = (
            await db.execute(select(MeetingSigninCode.id).where(MeetingSigninCode.code == candidate))
        ).scalar_one_or_none()
        if clash is None:
            row.code = candidate
            row.enabled = True
            row.closed_at = None
            await db.commit()
            await audit_operation(
                db, request, user, action="reset_signin_code",
                resource_type="meeting", resource_id=meeting.id, data_level="sensitive",
                new_value={"code": candidate},
            )
            await db.commit()
            return APIResponse(data=await _admin_payload(db, meeting, row))
    raise HTTPException(status_code=500, detail="签到码生成失败，请稍后重试")


@router.post(
    "/signin/m/{meeting_id}/close",
    response_model=APIResponse[dict],
    dependencies=[Depends(_manage), Depends(_operator)],
)
async def close_meeting_code(
    meeting_id: str, request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(_manage)
) -> APIResponse[dict]:
    """结束签到：之后扫码返回「本次签到已结束」。"""
    meeting = await _manage_meeting(db, meeting_id, user)
    row = await _ensure_code(db, meeting, user)
    row.enabled = False
    row.closed_at = _now_utc()
    await db.commit()
    await audit_operation(
        db, request, user, action="close_signin",
        resource_type="meeting", resource_id=meeting.id, data_level="sensitive",
        new_value={"code": row.code},
    )
    await db.commit()
    return APIResponse(data=await _admin_payload(db, meeting, row))


@router.post(
    "/signin/m/{meeting_id}/reopen",
    response_model=APIResponse[dict],
    dependencies=[Depends(_manage), Depends(_operator)],
)
async def reopen_meeting_code(
    meeting_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(_manage)
) -> APIResponse[dict]:
    """重新开放签到（误点结束时用），沿用原码。"""
    meeting = await _manage_meeting(db, meeting_id, user)
    row = await _ensure_code(db, meeting, user)
    row.enabled = True
    row.closed_at = None
    await db.commit()
    return APIResponse(data=await _admin_payload(db, meeting, row))


@router.get("/signin/m/{meeting_id}/list", response_model=APIResponse[dict])
async def read_signin_list(
    meeting_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(_query)
) -> APIResponse[dict]:
    """签到名单（查询权限即可，供院系/学校汇总）。"""
    meeting = await _manage_meeting(db, meeting_id, user)
    row = (
        await db.execute(
            select(MeetingSigninCode).where(
                MeetingSigninCode.meeting_id == meeting.id,
                MeetingSigninCode.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return APIResponse(
            data={
                "code": "",
                "enabled": False,
                "meeting_id": meeting.id,
                "title": meeting.title,
                "signed": 0,
                "expected": _expected(meeting),
                "signins": [],
            }
        )
    return APIResponse(data=await _admin_payload(db, meeting, row))


# ==================== 参会台账 ====================
class MarkRequest(BaseModel):
    """出勤裁定：只对参会名单内、带稳定人员编号的人生效。"""

    participant_id: str = Field(min_length=1, max_length=100)
    kind: Literal["late", "leave", "manual", "absent"]
    note: str = Field(default="", max_length=200)


async def _mark_target(meeting: MeetingRecord, participant_id: str) -> dict[str, str]:
    for item in roster_of(meeting):
        if item["participant_id"] == participant_id:
            return item
    raise HTTPException(
        status_code=422,
        detail="该人员不在本次活动的参会名单内，不能裁定出勤；名单外的扫码按列席登记。",
    )


@router.get("/signin/m/{meeting_id}/ledger", response_model=APIResponse[dict])
async def read_ledger(
    meeting_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(_query)
) -> APIResponse[dict]:
    """参会台账：应到 / 实到 / 迟到 / 请假 / 缺席，含列席人员。"""
    meeting = await _manage_meeting(db, meeting_id, user)
    return APIResponse(data=await build_ledger(db, meeting))


@router.post(
    "/signin/m/{meeting_id}/marks",
    response_model=APIResponse[dict],
    dependencies=[Depends(_manage), Depends(_operator)],
)
async def set_attendance_mark(
    meeting_id: str,
    payload: MarkRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_manage),
) -> APIResponse[dict]:
    """登记出勤裁定：迟到、请假、补签、缺席。扫码原始记录一律不改写。"""
    meeting = await _manage_meeting(db, meeting_id, user)
    target = await _mark_target(meeting, payload.participant_id)
    row = (
        await db.execute(
            select(MeetingAttendanceMark).where(
                MeetingAttendanceMark.meeting_id == meeting.id,
                MeetingAttendanceMark.participant_id == payload.participant_id,
                MeetingAttendanceMark.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    previous = {"kind": row.kind, "note": row.note} if row is not None else None
    if row is None:
        row = MeetingAttendanceMark(
            tenant_id=meeting.tenant_id,
            meeting_id=meeting.id,
            participant_id=payload.participant_id,
            name=target["name"],
            kind=payload.kind,
            note=payload.note,
            marked_by=str(user.id),
            marked_at=_now_utc(),
        )
        db.add(row)
    else:
        row.kind = payload.kind
        row.note = payload.note
        row.name = target["name"]
        row.marked_by = str(user.id)
        row.marked_at = _now_utc()
    await db.commit()
    await audit_operation(
        db,
        request,
        user,
        action="mark_attendance",
        resource_type="meeting",
        resource_id=meeting.id,
        data_level="sensitive",
        old_value=previous,
        new_value={"participant_id": payload.participant_id, "name": target["name"],
                   "kind": payload.kind, "kind_label": STATUS_LABELS.get(payload.kind, ""),
                   "note": payload.note},
    )
    await db.commit()
    return APIResponse(data=await build_ledger(db, meeting))


@router.delete(
    "/signin/m/{meeting_id}/marks/{participant_id}",
    response_model=APIResponse[dict],
    dependencies=[Depends(_manage), Depends(_operator)],
)
async def clear_attendance_mark(
    meeting_id: str,
    participant_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_manage),
) -> APIResponse[dict]:
    """撤销裁定，回到"按扫码事实判断"。"""
    meeting = await _manage_meeting(db, meeting_id, user)
    row = (
        await db.execute(
            select(MeetingAttendanceMark).where(
                MeetingAttendanceMark.meeting_id == meeting.id,
                MeetingAttendanceMark.participant_id == participant_id,
                MeetingAttendanceMark.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="该人员没有出勤裁定记录")
    row.is_deleted = True
    await db.commit()
    await audit_operation(
        db,
        request,
        user,
        action="clear_attendance_mark",
        resource_type="meeting",
        resource_id=meeting.id,
        data_level="sensitive",
        old_value={"participant_id": participant_id, "name": row.name, "kind": row.kind},
    )
    await db.commit()
    return APIResponse(data=await build_ledger(db, meeting))


@router.get("/signin/m/{meeting_id}/ledger.csv")
async def export_ledger(
    meeting_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_query),
) -> Response:
    """导出台账（UTF-8 BOM，Excel 直接打开不乱码），导出动作留审计。"""
    meeting = await _manage_meeting(db, meeting_id, user)
    ledger = await build_ledger(db, meeting)
    await audit_operation(
        db,
        request,
        user,
        action="export_signin_ledger",
        resource_type="meeting",
        resource_id=meeting.id,
        data_level="sensitive",
        new_value=ledger["summary"],
    )
    await db.commit()
    name = quote(ledger_filename(ledger))
    return Response(
        content=ledger_csv(ledger),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=\"ledger.csv\"; filename*=UTF-8''{name}",
            "Cache-Control": "no-store",
        },
    )
