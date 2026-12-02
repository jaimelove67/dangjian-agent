"""党费缴纳台账服务：清单解析、进度汇总、未缴催缴。

分层与签到台账一致：纯逻辑（解析、口径换算）放模块级函数，便于单测；数据库读写集中在
``PartyFeeService``，不把口径散落到 API 层。

关键口径见 ``app/models/party_fee.py`` 模块文档：只记实缴、进度按人数、一人一月一条。
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Sequence

from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cn_time import CN_TZ, now_utc
from app.models.member import MemberProfile
from app.models.party_fee import PartyFeePayment
from app.models.user import User
from app.models.user import UserRole
from app.rules.member_stages import STAGE_LABELS
from app.services.bulk_account_service import ProfileBrief, match_profile
from app.services.internal_notification_service import InternalNotificationService
from app.services.org_scope import accessible_org_units

# 应缴对象：预备党员与正式党员。申请人、积极分子、发展对象尚未成为党员，不缴党费。
FEE_STAGES = ("probationary", "member")
MAX_IMPORT_ROWS = 2000
DEFAULT_METHOD = "现金"

HEADERS = ("姓名", "组织", "学号工号", "月份", "金额", "缴纳日期", "方式", "备注")
ALIASES = {
    "姓名": ("姓名", "名字", "name"),
    "组织": ("组织", "支部", "所属组织", "所属支部", "组织名称", "org"),
    "学号工号": ("学号工号", "学号", "工号", "档案编号", "编号", "member_no"),
    "月份": ("月份", "所属月份", "缴费月份", "党费月份", "期间", "period"),
    "金额": ("金额", "缴费金额", "党费金额", "实缴金额", "amount"),
    "缴纳日期": ("缴纳日期", "缴费日期", "日期", "缴纳时间", "paid_at"),
    "方式": ("方式", "缴纳方式", "渠道", "method"),
    "备注": ("备注", "说明", "note"),
}

METHODS = ("现金", "微信", "支付宝", "银行代扣", "转账", "其他")
_PERIOD_RE = re.compile(r"^(\d{4})[-/.年]?(\d{1,2})月?$")
_NUMBER_CLEAN = re.compile(r"[¥￥,，\s元]")


class FeeSheetError(ValueError):
    """清单文件本身不可用（格式、表头、空表）。"""


@dataclass
class FeeRow:
    row_no: int
    name: str = ""
    org: str = ""
    member_no: str = ""
    period: str = ""
    amount: str = ""
    paid_at: str = ""
    method: str = ""
    note: str = ""


# ==================== 纯逻辑：解析与换算 ====================
def current_period() -> str:
    """当前自然月（东八区），作为页面与接口的默认月份。"""
    return now_utc().astimezone(CN_TZ).strftime("%Y-%m")


def normalize_period(raw: Any) -> str:
    """把 2026-11 / 2026/11 / 2026年11月 / 202611 统一成 ``YYYY-MM``。

    解析失败直接报错而不是猜一个月份：党费按月对账，月份错了整份台账都错。
    """
    text = str(raw or "").strip()
    if not text:
        raise ValueError("月份为空")
    if isinstance(raw, datetime):  # Excel 里填了日期
        return raw.strftime("%Y-%m")
    match = _PERIOD_RE.match(text)
    if match:
        year, month = int(match.group(1)), int(match.group(2))
        if 1 <= month <= 12:
            return f"{year:04d}-{month:02d}"
    # 纯数字 202611 在 Excel 里可能被读成 202611.0
    if re.fullmatch(r"\d{6}(\.0+)?", text):
        digits = text.split(".")[0]
        year, month = int(digits[:4]), int(digits[4:])
        if 1 <= month <= 12:
            return f"{year:04d}-{month:02d}"
    raise ValueError(f"月份「{text}」无法识别，请写成 2026-11 这样的格式")


def parse_amount(raw: Any) -> Decimal:
    """金额归一：去掉币种符号与千分位，统一两位小数。"""
    text = _NUMBER_CLEAN.sub("", str(raw or ""))
    if not text:
        raise ValueError("金额为空")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"金额「{raw}」不是有效数字") from exc
    if value < 0:
        raise ValueError("金额不能为负数")
    return value.quantize(Decimal("0.01"))


def parse_paid_at(raw: Any, period: str) -> datetime:
    """缴纳日期：留空时取该月 1 日，仅用于展示与排序，不参与进度计算。"""
    text = str(raw or "").strip()
    if not text:
        year, month = period.split("-")
        return datetime(int(year), int(month), 1, 0, 0, 0)
    if isinstance(raw, datetime):
        return raw
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y-%m-%d %H:%M:%S", "%Y%m%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f"缴纳日期「{text}」无法识别，请写成 2026-11-05")


def coverage(paid: int, expected: int) -> float:
    """缴纳覆盖率，保留三位小数；应缴为 0 时按 0 处理，不返回 NaN。"""
    if expected <= 0:
        return 0.0
    return round(min(paid / expected, 1.0), 3)


def amount_text(value: Decimal | int | float | None) -> str:
    return f"{Decimal(str(value or 0)).quantize(Decimal('0.01'))}"


def _cell_text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    return str(value or "").strip()


def _alias_index(header: Sequence[Any]) -> dict[str, int]:
    index: dict[str, int] = {}
    for position, cell in enumerate(header):
        label = _cell_text(cell)
        if not label:
            continue
        for canonical, aliases in ALIASES.items():
            if label in aliases and canonical not in index:
                index[canonical] = position
    return index


def _decode(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise FeeSheetError("文件编码无法识别，请另存为 UTF-8 或 GBK 后再上传")


def _matrix(content: bytes) -> list[Sequence[Any]]:
    """把上传文件读成二维表：.xlsx 走 openpyxl，其余按 CSV 解析。"""
    if content[:2] == b"PK":
        try:
            workbook = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
        except Exception as exc:  # openpyxl 对坏文件的异常类型不统一
            raise FeeSheetError(f"无法读取该表格（{exc}）") from exc
        sheet = workbook.worksheets[0]
        return [row for row in sheet.iter_rows(values_only=True)]
    reader = csv.reader(io.StringIO(_decode(content)))
    return [row for row in reader]


def read_rows(content: bytes) -> list[FeeRow]:
    """解析清单；表头缺少「姓名」「月份」「金额」直接整体报错。"""
    matrix = _matrix(content)
    if not matrix:
        raise FeeSheetError("清单是空的：请先下载模板再填写")
    index = _alias_index(matrix[0])
    missing = [name for name in ("姓名", "月份", "金额") if name not in index]
    if missing:
        raise FeeSheetError(
            f"清单缺少「{'、'.join(missing)}」列：表头应为 {'、'.join(HEADERS)}；"
            "如需模板请点「下载模板」"
        )

    def take(cells: Sequence[Any], column: str) -> str:
        position = index.get(column)
        if position is None or position >= len(cells):
            return ""
        return _cell_text(cells[position])

    rows: list[FeeRow] = []
    for offset, cells in enumerate(matrix[1:], start=2):
        if cells is None or all(_cell_text(cell) == "" for cell in cells):
            continue
        rows.append(
            FeeRow(
                row_no=offset,
                name=take(cells, "姓名"),
                org=take(cells, "组织"),
                member_no=take(cells, "学号工号"),
                period=take(cells, "月份"),
                amount=take(cells, "金额"),
                paid_at=take(cells, "缴纳日期"),
                method=take(cells, "方式"),
                note=take(cells, "备注"),
            )
        )
        if len(rows) > MAX_IMPORT_ROWS:
            raise FeeSheetError(f"清单超过单次上限 {MAX_IMPORT_ROWS} 行：请按月分批上传")
    if not rows:
        raise FeeSheetError("清单里没有数据行：请从第 2 行开始填写")
    return rows


def build_template() -> bytes:
    """生成 CSV 模板（带 BOM，Excel 打开不乱码）。"""
    from app.core.csv_io import csv_bytes

    return csv_bytes(
        HEADERS,
        [
            ("张三", "中共XX大学XX学院学生第一支部委员会", "20230001", current_period(), "0.20", "", "现金", ""),
            ("李四", "", "20230002", current_period(), "15.00", "", "微信", "教工党员"),
        ],
    )


# ==================== 数据库读写 ====================
class PartyFeeService:
    def __init__(self, db: AsyncSession, user: User) -> None:
        self.db = db
        self.user = user

    # ---------- 范围 ----------
    async def _scope(self) -> tuple[list[str], dict[str, str]]:
        orgs = await accessible_org_units(self.db, self.user)
        return [str(org.id) for org in orgs], {str(org.id): org.name for org in orgs}

    async def _expected_profiles(self, org_ids: list[str]) -> list[MemberProfile]:
        if not org_ids:
            return []
        statement = (
            select(MemberProfile)
            .where(
                MemberProfile.tenant_id == str(self.user.tenant_id),
                MemberProfile.org_unit_id.in_(org_ids),
                MemberProfile.is_deleted.is_(False),
                MemberProfile.is_active.is_(True),
                MemberProfile.current_stage.in_(FEE_STAGES),
            )
            .order_by(MemberProfile.org_name, MemberProfile.name)
        )
        return list((await self.db.execute(statement)).scalars().all())

    async def _payments(self, period: str, org_ids: list[str]) -> list[PartyFeePayment]:
        if not org_ids:
            return []
        statement = select(PartyFeePayment).where(
            PartyFeePayment.tenant_id == str(self.user.tenant_id),
            PartyFeePayment.period == period,
            PartyFeePayment.org_unit_id.in_(org_ids),
            PartyFeePayment.is_deleted.is_(False),
        )
        return list((await self.db.execute(statement)).scalars().all())

    @staticmethod
    def _stage_label(stage: str) -> str:
        for item in STAGE_LABELS:
            if item.value == stage:
                return STAGE_LABELS[item]
        return stage

    # ---------- 汇总 ----------
    async def overview(self, period: str) -> dict[str, Any]:
        org_ids, org_names = await self._scope()
        profiles = await self._expected_profiles(org_ids)
        paid_rows = await self._payments(period, org_ids)
        paid_by_profile = {row.profile_id: row for row in paid_rows}

        buckets: dict[str, dict[str, Any]] = {}
        for profile in profiles:
            org_id = str(profile.org_unit_id or "")
            bucket = buckets.setdefault(
                org_id,
                {
                    "org_unit_id": org_id,
                    "org_name": org_names.get(org_id, profile.org_name or ""),
                    "expected": 0,
                    "paid": 0,
                    "amount": Decimal("0"),
                },
            )
            bucket["expected"] += 1
            payment = paid_by_profile.get(str(profile.id))
            if payment is not None:
                bucket["paid"] += 1
                bucket["amount"] += payment.amount

        rows = []
        for bucket in buckets.values():
            bucket["unpaid"] = bucket["expected"] - bucket["paid"]
            bucket["coverage"] = coverage(bucket["paid"], bucket["expected"])
            bucket["amount"] = amount_text(bucket["amount"])
            rows.append(bucket)
        rows.sort(key=lambda item: (item["org_name"], item["org_unit_id"]))

        total_expected = sum(item["expected"] for item in rows)
        total_paid = sum(item["paid"] for item in rows)
        total_amount = sum((Decimal(item["amount"]) for item in rows), Decimal("0"))
        # user.role 从库里取出是 str，不是 UserRole 枚举，不能直接取 .value
        role_key = getattr(self.user.role, "value", str(self.user.role))
        return {
            "period": period,
            "scope_label": {
                UserRole.SYSTEM_ADMIN.value: "全部租户",
                UserRole.SCHOOL_ADMIN.value: "全校",
                UserRole.DEPARTMENT_ADMIN.value: "本院系",
                UserRole.BRANCH_SECRETARY.value: "本支部",
                UserRole.ORGANIZER.value: "本支部",
            }.get(role_key, "本人范围"),
            "totals": {
                "expected": total_expected,
                "paid": total_paid,
                "unpaid": total_expected - total_paid,
                "amount": amount_text(total_amount),
                "coverage": coverage(total_paid, total_expected),
            },
            "orgs": rows,
            "periods": await self._recent_periods(),
        }

    async def _recent_periods(self, months: int = 12) -> list[str]:
        rows = (
            await self.db.execute(
                select(PartyFeePayment.period)
                .where(
                    PartyFeePayment.tenant_id == str(self.user.tenant_id),
                    PartyFeePayment.is_deleted.is_(False),
                )
                .distinct()
                .order_by(PartyFeePayment.period.desc())
                .limit(months)
            )
        ).scalars().all()
        periods = [str(item) for item in rows]
        if current_period() not in periods:
            periods.insert(0, current_period())
        return periods

    # ---------- 名单 ----------
    async def roster(
        self,
        period: str,
        *,
        org_unit_id: str = "",
        status: str = "",
        keyword: str = "",
    ) -> dict[str, Any]:
        org_ids, org_names = await self._scope()
        if org_unit_id and org_unit_id not in org_ids:
            raise HTTPException(403, "该组织不在当前账号的管理范围内")
        target_orgs = [org_unit_id] if org_unit_id else org_ids
        profiles = await self._expected_profiles(target_orgs)
        paid_rows = await self._payments(period, target_orgs)
        paid_by_profile = {row.profile_id: row for row in paid_rows}

        needle = keyword.strip()
        items = []
        for profile in profiles:
            payment = paid_by_profile.get(str(profile.id))
            state = "paid" if payment is not None else "unpaid"
            if status in {"paid", "unpaid"} and state != status:
                continue
            # 只按姓名做包含匹配：档案里没有稳定的学号字段，按身份证尾号匹配会误伤
            if needle and needle not in (profile.name or ""):
                continue
            org_id = str(profile.org_unit_id or "")
            items.append(
                {
                    "profile_id": str(profile.id),
                    "name": profile.name or "",
                    "org_unit_id": org_id,
                    "org_name": org_names.get(org_id, profile.org_name or ""),
                    "stage": profile.current_stage,
                    "stage_label": self._stage_label(profile.current_stage),
                    "status": state,
                    "amount": amount_text(payment.amount) if payment else "",
                    "paid_at": payment.paid_at.isoformat() if payment else "",
                    "method": payment.method if payment else "",
                    "note": payment.note if payment else "",
                    "has_account": bool(profile.user_id),
                }
            )
        return {
            "period": period,
            "items": items,
            "total": len(items),
            "paid": sum(1 for item in items if item["status"] == "paid"),
        }

    # ---------- 登记 ----------
    async def _profile_in_scope(self, profile_id: str) -> MemberProfile:
        org_ids, _ = await self._scope()
        profile = (
            await self.db.execute(
                select(MemberProfile).where(
                    MemberProfile.id == profile_id,
                    MemberProfile.tenant_id == str(self.user.tenant_id),
                    MemberProfile.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if profile is None:
            raise HTTPException(404, "档案不存在或不属于本校")
        if str(profile.org_unit_id or "") not in org_ids:
            raise HTTPException(403, "该人员不在当前账号的管理范围内")
        if profile.current_stage not in FEE_STAGES:
            raise HTTPException(422, "该人员尚未成为预备党员，不产生党费")
        return profile

    async def _upsert(
        self,
        profile: MemberProfile,
        *,
        period: str,
        amount: Decimal,
        paid_at: datetime,
        method: str,
        note: str,
        source: str,
        org_names: dict[str, str],
    ) -> tuple[PartyFeePayment, bool]:
        existing = (
            await self.db.execute(
                select(PartyFeePayment).where(
                    PartyFeePayment.tenant_id == str(self.user.tenant_id),
                    PartyFeePayment.profile_id == str(profile.id),
                    PartyFeePayment.period == period,
                )
            )
        ).scalar_one_or_none()
        org_id = str(profile.org_unit_id or "")
        created = existing is None
        row = existing or PartyFeePayment(
            tenant_id=str(self.user.tenant_id),
            profile_id=str(profile.id),
            period=period,
        )
        row.name = profile.name or ""
        row.org_unit_id = org_id
        row.org_name = org_names.get(org_id, profile.org_name or "")
        row.amount = amount
        row.paid_at = paid_at
        row.method = method
        row.note = note
        row.source = source
        row.recorded_by = str(self.user.id)
        row.is_deleted = False
        if created:
            self.db.add(row)
        await self.db.flush()
        return row, created

    async def record(
        self,
        *,
        profile_id: str,
        period: str,
        amount: str | Decimal,
        paid_at: str | None = None,
        method: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        try:
            period_value = normalize_period(period or current_period())
            amount_value = parse_amount(amount)
            paid_value = parse_paid_at(paid_at, period_value)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        profile = await self._profile_in_scope(profile_id)
        _, org_names = await self._scope()
        row, created = await self._upsert(
            profile,
            period=period_value,
            amount=amount_value,
            paid_at=paid_value,
            method=(method or DEFAULT_METHOD).strip()[:20],
            note=note.strip()[:500],
            source="manual",
            org_names=org_names,
        )
        return {
            "id": str(row.id),
            "period": row.period,
            "name": row.name,
            "amount": amount_text(row.amount),
            "created": created,
        }

    async def cancel(self, profile_id: str, period: str) -> dict[str, Any]:
        """撤销一条记录（软删除）。错登要能撤，否则只能改库。"""
        period_value = normalize_period(period)
        row = (
            await self.db.execute(
                select(PartyFeePayment).where(
                    PartyFeePayment.tenant_id == str(self.user.tenant_id),
                    PartyFeePayment.profile_id == profile_id,
                    PartyFeePayment.period == period_value,
                    PartyFeePayment.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if row is None:
            raise HTTPException(404, "该人员在此时段没有缴纳记录")
        row.is_deleted = True
        await self.db.flush()
        return {"profile_id": profile_id, "period": period_value, "deleted": True}

    # ---------- 导入 ----------
    async def import_rows(self, content: bytes, *, dry_run: bool) -> dict[str, Any]:
        """导入清单文件。解析归解析，写入归 :meth:`apply_rows`，两条数据源共用一套口径。"""
        return await self.apply_rows(read_rows(content), dry_run=dry_run, source="import")

    async def apply_rows(
        self, rows: list[FeeRow], *, dry_run: bool, source: str = "import"
    ) -> dict[str, Any]:
        """把已解析的明细写入台账。

        文件导入与外部接口拉取都走这里，保证人员匹配、一人一月一条、
        ``created/updated`` 统计与失败原因的口径完全一致。
        """
        org_ids, org_names = await self._scope()
        profiles = await self._expected_profiles(org_ids)
        briefs = [
            ProfileBrief(
                id=str(profile.id),
                name=profile.name or "",
                org_name=org_names.get(str(profile.org_unit_id or ""), profile.org_name or ""),
                stage=profile.current_stage,
                user_id=str(profile.user_id or ""),
            )
            for profile in profiles
        ]
        by_id = {str(profile.id): profile for profile in profiles}

        errors: list[dict[str, Any]] = []
        preview: list[dict[str, Any]] = []
        created = updated = 0
        for row in rows:
            try:
                period_value = normalize_period(row.period)
                amount_value = parse_amount(row.amount)
                paid_value = parse_paid_at(row.paid_at, period_value)
            except ValueError as exc:
                errors.append({"row_no": row.row_no, "name": row.name, "reason": str(exc)})
                continue
            brief, problem = match_profile(row, briefs)
            if brief is None:
                errors.append(
                    {"row_no": row.row_no, "name": row.name, "reason": problem or "未匹配到档案"}
                )
                continue
            profile = by_id[brief.id]
            if dry_run:
                exists = (
                    await self.db.execute(
                        select(PartyFeePayment.id).where(
                            PartyFeePayment.tenant_id == str(self.user.tenant_id),
                            PartyFeePayment.profile_id == brief.id,
                            PartyFeePayment.period == period_value,
                        )
                    )
                ).scalar_one_or_none()
                action = "更新" if exists else "新增"
                if exists:
                    updated += 1
                else:
                    created += 1
                if len(preview) < 50:
                    preview.append(
                        {
                            "row_no": row.row_no,
                            "name": row.name,
                            "org_name": brief.org_name,
                            "period": period_value,
                            "amount": amount_text(amount_value),
                            "action": action,
                        }
                    )
                continue
            _, is_new = await self._upsert(
                profile,
                period=period_value,
                amount=amount_value,
                paid_at=paid_value,
                method=(row.method or DEFAULT_METHOD).strip()[:20],
                note=row.note.strip()[:500],
                source=source,
                org_names=org_names,
            )
            if is_new:
                created += 1
            else:
                updated += 1

        return {
            "dry_run": dry_run,
            "total": len(rows),
            "created": created,
            "updated": updated,
            "failed": len(errors),
            "errors": errors[:100],
            "preview": preview,
        }

    # ---------- 催缴 ----------
    async def remind(self, period: str, org_unit_id: str = "") -> dict[str, Any]:
        roster = await self.roster(period, org_unit_id=org_unit_id, status="unpaid")
        unpaid = roster["items"]
        if not unpaid:
            return {"period": period, "sent": 0, "skipped": 0, "message": "该范围内没有未缴人员"}
        notifier = InternalNotificationService(self.db, self.user)
        sent = skipped = 0
        for item in unpaid:
            # 只有关联了登录账号的人才能收到站内提醒；没关联的计入 skipped，由支部线下通知
            user_id = (
                await self.db.execute(
                    select(MemberProfile.user_id).where(MemberProfile.id == item["profile_id"])
                )
            ).scalar_one_or_none()
            if not user_id:
                skipped += 1
                continue
            await notifier.send(
                title=f"党费缴纳提醒（{period}）",
                content=(
                    f"{item['name']}同志：系统显示你 {period} 的党费尚未登记缴纳。"
                    "如已缴纳，请联系支部核对；如尚未缴纳，请按支部通知办理。"
                ),
                category="reminder",
                recipient_id=str(user_id),
            )
            sent += 1
        return {"period": period, "sent": sent, "skipped": skipped}

    # ---------- 本人 ----------
    async def my_records(self) -> dict[str, Any]:
        profile = (
            await self.db.execute(
                select(MemberProfile).where(
                    MemberProfile.user_id == str(self.user.id),
                    MemberProfile.tenant_id == str(self.user.tenant_id),
                    MemberProfile.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if profile is None:
            return {
                "profile": None,
                "items": [],
                "current_period": current_period(),
                "current_paid": False,
                "message": "当前账号尚未关联党员档案，请联系支部在「党员名册与归属」中关联",
            }
        rows = list(
            (
                await self.db.execute(
                    select(PartyFeePayment)
                    .where(
                        PartyFeePayment.tenant_id == str(self.user.tenant_id),
                        PartyFeePayment.profile_id == str(profile.id),
                        PartyFeePayment.is_deleted.is_(False),
                    )
                    .order_by(PartyFeePayment.period.desc())
                    .limit(24)
                )
            )
            .scalars()
            .all()
        )
        period = current_period()
        # 单独查本月是否已缴：records 只取最近 24 条，不能据此判断当月状态
        current_paid = (
            await self.db.execute(
                select(PartyFeePayment.id).where(
                    PartyFeePayment.tenant_id == str(self.user.tenant_id),
                    PartyFeePayment.profile_id == str(profile.id),
                    PartyFeePayment.period == period,
                    PartyFeePayment.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none() is not None
        return {
            "profile": {
                "name": profile.name or "",
                "org_name": profile.org_name or "",
                "stage": profile.current_stage,
                "stage_label": self._stage_label(profile.current_stage),
                "payable": profile.current_stage in FEE_STAGES,
            },
            "items": [
                {
                    "period": row.period,
                    "amount": amount_text(row.amount),
                    "paid_at": row.paid_at.isoformat() if row.paid_at else "",
                    "method": row.method,
                    "note": row.note,
                }
                for row in rows
            ],
            "current_period": period,
            "current_paid": any(row.period == period for row in rows),
        }
