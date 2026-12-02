"""参会台账：把扫码事实与人工裁定合并成「应到 / 实到 / 迟到 / 请假 / 缺席」。

三条口径，写死在代码里，不再各处解释：

1. **事实与裁定分开**。``meeting_signins`` 只记"谁在几点扫了码"，是机器事实；
   "迟到 / 请假 / 补签 / 缺席"是人做的判断，存 ``meeting_attendance_marks``，带判定人
   与理由。两者按 ``participant_id``（退化为姓名）合并，人工裁定优先，但扫码与"缺席"
   冲突时只标提示、不自动改判——把矛盾交回给支书，而不是替他决定。
2. **请假计入应到，不计入实到**。应到人数就是名单人数，不因请假而减少，否则出勤率
   会因为"多请假"而虚高。
3. **只有真的用起来才改变口径**。既有会议全部是人工勾选 ``attended``，若一律改按扫码
   统计，历史出勤率会瞬间归零。因此只有"已生成签到码且有签到记录或人工裁定"的会议
   才按台账口径计入，其余沿用原人工勾选（见 :func:`attended_map`）。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cn_time import iso_cn, now_utc
from app.core.csv_io import csv_document
from app.models.meeting import MeetingRecord
from app.models.meeting_signin import (
    MeetingAttendanceMark,
    MeetingSignin,
    MeetingSigninCode,
)
from app.models.user import User
from app.services.activity_service import ACTIVITY_TYPES

STATUS_LABELS = {
    "present": "已签到",
    "late": "迟到",
    "leave": "请假",
    "manual": "补签",
    "absent": "缺席",
}
# 支书可下的人工裁定（present 由扫码自动得出，不需要人工造一条）
MARK_KINDS = ("late", "leave", "manual", "absent")
# 计入实到：签到、迟到、补签。请假与缺席不计。
ATTENDED_STATUSES = frozenset({"present", "late", "manual"})

LEDGER_NOTICE = (
    "应到人数按参会名单计，请假不减少应到；实到 = 已签到 + 迟到 + 补签。"
    "扫码只证明「何时到」，迟到、请假、补签由支部书记在台账中裁定并留痕，"
    "被裁定的记录不会改动扫码原始记录。"
)


# ==================== 名单 ====================
def roster_of(meeting: MeetingRecord) -> list[dict[str, str]]:
    """应到名单：只取有稳定人员编号的项，缺编号的无法与签到对齐。"""
    participants = meeting.participants if isinstance(meeting.participants, list) else []
    roster: list[dict[str, str]] = []
    for item in participants:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        pid = str(item.get("participant_id") or "").strip()
        if name and pid:
            roster.append({"participant_id": pid, "name": name})
    return roster


def expected_of(meeting: MeetingRecord) -> int:
    participants = meeting.participants if isinstance(meeting.participants, list) else []
    return len(participants)


# ==================== 读取 ====================
async def _signin_rows(db: AsyncSession, meeting_id: str) -> list[MeetingSignin]:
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


async def _mark_rows(db: AsyncSession, meeting_id: str) -> list[MeetingAttendanceMark]:
    return list(
        (
            await db.execute(
                select(MeetingAttendanceMark)
                .where(
                    MeetingAttendanceMark.meeting_id == meeting_id,
                    MeetingAttendanceMark.is_deleted.is_(False),
                )
                .order_by(MeetingAttendanceMark.marked_at.asc())
            )
        )
        .scalars()
        .all()
    )


async def _code_row(db: AsyncSession, meeting_id: str) -> MeetingSigninCode | None:
    return (
        await db.execute(
            select(MeetingSigninCode).where(
                MeetingSigninCode.meeting_id == meeting_id,
                MeetingSigninCode.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()


async def _marker_names(db: AsyncSession, marks: Sequence[MeetingAttendanceMark]) -> dict[str, str]:
    """把判定人编号换成姓名，台账要给存档看，不能只留一串 ID。"""
    ids = {item.marked_by for item in marks if item.marked_by}
    if not ids:
        return {}
    rows = (await db.execute(select(User).where(User.id.in_(ids)))).scalars().all()
    return {str(row.id): str(row.name or row.username or "") for row in rows}


# ==================== 台账 ====================
async def build_ledger(db: AsyncSession, meeting: MeetingRecord) -> dict[str, Any]:
    """一人的出席结论 = 人工裁定 > 扫码事实 > 缺席。"""
    roster = roster_of(meeting)
    signins = await _signin_rows(db, str(meeting.id))
    marks = await _mark_rows(db, str(meeting.id))
    code = await _code_row(db, str(meeting.id))
    names = await _marker_names(db, marks)

    mark_by_pid: dict[str, MeetingAttendanceMark] = {}
    mark_by_name: dict[str, MeetingAttendanceMark] = {}
    for item in marks:
        if item.participant_id:
            mark_by_pid.setdefault(item.participant_id, item)
        if item.name:
            mark_by_name.setdefault(item.name, item)

    signin_by_pid: dict[str, MeetingSignin] = {}
    signin_by_name: dict[str, MeetingSignin] = {}
    for item in signins:
        if item.participant_id:
            signin_by_pid.setdefault(item.participant_id, item)
        if item.name:
            signin_by_name.setdefault(item.name, item)

    roster_pids = {item["participant_id"] for item in roster}
    roster_names = {item["name"] for item in roster}

    counts = dict.fromkeys(STATUS_LABELS, 0)
    members: list[dict[str, Any]] = []
    for index, item in enumerate(roster, start=1):
        pid, name = item["participant_id"], item["name"]
        mark = mark_by_pid.get(pid) or mark_by_name.get(name)
        signin = signin_by_pid.get(pid) or signin_by_name.get(name)
        if mark is not None:
            status, source = mark.kind, "mark"
        elif signin is not None:
            status, source = "present", "signin"
        else:
            status, source = "absent", "none"
        counts[status] = counts.get(status, 0) + 1
        members.append(
            {
                "index": index,
                "participant_id": pid,
                "name": name,
                "status": status,
                "status_label": STATUS_LABELS.get(status, status),
                "source": source,
                "signed_at": iso_cn(signin.signed_at) if signin is not None else None,
                # 已扫码却被判缺席：只提示复核，不替支书改判
                "conflict": bool(signin is not None and status == "absent"),
                "mark_note": mark.note if mark is not None else "",
                "marked_by_name": names.get(str(mark.marked_by), "") if mark is not None else "",
                "marked_at": iso_cn(mark.marked_at) if mark is not None else None,
            }
        )

    guests = [
        {
            "name": item.name,
            "org_name": item.org_name,
            "phone_tail": item.phone_tail,
            "signed_at": iso_cn(item.signed_at),
        }
        for item in signins
        if item.participant_id not in roster_pids and item.name not in roster_names
    ]

    expected = len(roster)
    attended = sum(counts[key] for key in ATTENDED_STATUSES)
    if signins:
        basis = "signin"
    elif marks:
        basis = "mark"
    else:
        basis = "none"
    return {
        "meeting_id": str(meeting.id),
        "title": meeting.title,
        "activity_type": meeting.activity_type,
        "activity_type_label": ACTIVITY_TYPES.get(meeting.activity_type, meeting.activity_type),
        "scheduled_on": meeting.scheduled_on.isoformat() if meeting.scheduled_on else None,
        "held_on": meeting.held_on.isoformat() if meeting.held_on else None,
        "review_status": meeting.review_status,
        "code": code.code if code is not None else "",
        "code_enabled": bool(code is not None and code.enabled and code.closed_at is None),
        "basis": basis,
        # 有签到码但一条记录都没有：界面上要说清"这不是零出勤，是没用起来"
        "unused": code is not None and not signins and not marks,
        "summary": {
            "expected": expected,
            "present": counts["present"],
            "late": counts["late"],
            "manual": counts["manual"],
            "leave": counts["leave"],
            "absent": counts["absent"],
            "attended": attended,
            "rate": round(attended / expected * 100, 1) if expected else None,
            "guest": len(guests),
            "signed": len(signins),
        },
        "members": members,
        "guests": guests,
        "notice": LEDGER_NOTICE,
    }


def ledger_csv(ledger: dict[str, Any]) -> bytes:
    """台账导出：抬头写清是哪场会、统计口径，明细一人在一行。"""
    summary = ledger["summary"]
    rate = "—" if summary["rate"] is None else f"{summary['rate']}%"
    meta = [
        ["会议名称", ledger["title"]],
        ["会议类型", ledger["activity_type_label"]],
        ["计划日期", ledger["scheduled_on"] or ""],
        ["实际召开", ledger["held_on"] or ""],
        [
            "应到 / 实到 / 迟到 / 请假 / 缺席",
            f"{summary['expected']} / {summary['attended']} / {summary['late']}"
            f" / {summary['leave']} / {summary['absent']}",
        ],
        ["出勤率", rate],
        ["列席人数", summary["guest"]],
        ["导出时间", iso_cn(now_utc()) or ""],
        ["统计口径", LEDGER_NOTICE],
    ]
    headers = ["序号", "姓名", "出勤状态", "签到时间", "判定依据", "说明", "判定人", "判定时间"]
    source_labels = {"signin": "扫码签到", "mark": "人工裁定", "none": "未签到"}
    rows = [
        [
            item["index"],
            item["name"],
            item["status_label"],
            item["signed_at"] or "",
            source_labels.get(item["source"], item["source"]),
            item["mark_note"],
            item["marked_by_name"],
            item["marked_at"] or "",
        ]
        for item in ledger["members"]
    ]
    for index, guest in enumerate(ledger["guests"], start=len(rows) + 1):
        rows.append([index, guest["name"], "列席", guest["signed_at"] or "", "扫码签到", "", "", ""])
    return csv_document(meta, headers, rows)


def ledger_filename(ledger: dict[str, Any]) -> str:
    day = ledger["held_on"] or ledger["scheduled_on"] or date.today().isoformat()
    safe = "".join(ch for ch in ledger["title"] if ch not in '\\/:*?"<>|').strip()[:40]
    return f"{day}-{safe or '活动'}-签到台账.csv"


# ==================== 供考核使用 ====================
async def attended_map(
    db: AsyncSession, meetings: Sequence[MeetingRecord]
) -> dict[str, set[str]]:
    """按台账口径算出各会议的实到人员编号。

    只返回"真的用起来了"的会议：已生成签到码，且至少有一条签到或人工裁定。
    其余会议不出现在返回值里，调用方沿用原人工勾选，避免历史出勤率被清零。
    """
    ids = [str(item.id) for item in meetings]
    if not ids:
        return {}
    coded = {
        str(row.meeting_id)
        for row in (
            await db.execute(
                select(MeetingSigninCode).where(
                    MeetingSigninCode.meeting_id.in_(ids),
                    MeetingSigninCode.is_deleted.is_(False),
                )
            )
        )
        .scalars()
        .all()
    }
    if not coded:
        return {}
    signed = (
        (
            await db.execute(
                select(MeetingSignin).where(
                    MeetingSignin.meeting_id.in_(ids),
                    MeetingSignin.is_deleted.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    marked = (
        (
            await db.execute(
                select(MeetingAttendanceMark).where(
                    MeetingAttendanceMark.meeting_id.in_(ids),
                    MeetingAttendanceMark.is_deleted.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )

    # 姓名 → 人员编号，只用于兼容 055 之前没有 participant_id 的历史签到记录
    name_to_pid: dict[tuple[str, str], str] = {}
    for meeting in meetings:
        for item in roster_of(meeting):
            name_to_pid.setdefault((str(meeting.id), item["name"]), item["participant_id"])

    result: dict[str, set[str]] = {}
    not_attended: dict[str, set[str]] = {}
    for item in marked:
        meeting_id = str(item.meeting_id)
        pid = item.participant_id or name_to_pid.get((meeting_id, item.name), "")
        if not pid:
            continue
        result.setdefault(meeting_id, set())
        not_attended.setdefault(meeting_id, set())
        if item.kind in ATTENDED_STATUSES:
            result[meeting_id].add(pid)
        else:
            not_attended[meeting_id].add(pid)
    for item in signed:
        meeting_id = str(item.meeting_id)
        if meeting_id not in coded:
            continue
        pid = item.participant_id or name_to_pid.get((meeting_id, item.name), "")
        if not pid:
            continue
        result.setdefault(meeting_id, set()).add(pid)
    # 请假与缺席要扣掉：同一个人可能既扫了码又被裁定为请假/缺席，以裁定为准
    for meeting_id in result:
        result[meeting_id] -= not_attended.get(meeting_id, set())
    return result
