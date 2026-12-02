"""党费缴纳台账 API。

三条线：
- ``/party-fee/overview``、``/party-fee/roster``：按支部看进度与未缴名单（支部书记及以上）；
- ``/party-fee/payments``、``/party-fee/import``、``/party-fee/remind``：登记、批量导入与催缴（写操作）；
- ``/party-fee/my``：本人缴纳记录，只回本人，不接受前端传人员编号。

口径见 ``app/models/party_fee.py``：只记实缴、进度按人数、一人一月一条。
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.audit import audit_operation
from app.core.csv_io import csv_document
from app.core.security import Permission
from app.db.session import get_db
from app.deps import require_permissions
from app.models.user import User
from app.schemas.common import APIResponse
from app.services.party_fee_service import (
    METHODS,
    PartyFeeService,
    build_template,
    current_period,
    normalize_period,
)

router = APIRouter()

_query = require_permissions(Permission.PARTY_FEE_QUERY)
_manage = require_permissions(Permission.PARTY_FEE_MANAGE)
_self = require_permissions(Permission.PARTY_FEE_SELF)


def response(request: Request, data: object) -> APIResponse:
    return APIResponse(data=data, trace_id=getattr(request.state, "trace_id", None))


def _period(value: str | None) -> str:
    try:
        return normalize_period(value or current_period())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


class PaymentRequest(BaseModel):
    profile_id: str = Field(min_length=1, max_length=36)
    period: str = Field(default="", max_length=10)
    amount: str = Field(min_length=1, max_length=20)
    paid_at: str | None = Field(default=None, max_length=20)
    method: str = Field(default="", max_length=20)
    note: str = Field(default="", max_length=500)


class RemindRequest(BaseModel):
    period: str = Field(default="", max_length=10)
    org_unit_id: str = Field(default="", max_length=36)


@router.get("/party-fee/overview", response_model=APIResponse[dict], summary="党费缴纳进度")
async def overview(
    request: Request,
    period: str = Query("", max_length=10),
    user: User = Depends(_query),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = PartyFeeService(db, user)
    return response(request, await service.overview(_period(period)))


@router.get("/party-fee/roster", response_model=APIResponse[dict], summary="应缴与已缴名单")
async def roster(
    request: Request,
    period: str = Query("", max_length=10),
    org_unit_id: str = Query("", max_length=36),
    status: str = Query("", pattern="^(paid|unpaid)?$"),
    keyword: str = Query("", max_length=50),
    user: User = Depends(_query),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = PartyFeeService(db, user)
    data = await service.roster(
        _period(period), org_unit_id=org_unit_id, status=status, keyword=keyword
    )
    return response(request, data)


@router.post("/party-fee/payments", response_model=APIResponse[dict], summary="登记一条党费")
async def record_payment(
    body: PaymentRequest,
    request: Request,
    user: User = Depends(_manage),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = PartyFeeService(db, user)
    data = await service.record(
        profile_id=body.profile_id,
        period=body.period,
        amount=body.amount,
        paid_at=body.paid_at,
        method=body.method,
        note=body.note,
    )
    await audit_operation(
        db,
        request,
        user,
        action="party_fee_record",
        resource_type="party_fee_payment",
        resource_id=str(data["id"]),
        data_level="internal",
        new_value={
            "profile_id": body.profile_id,
            "period": data["period"],
            "amount": data["amount"],
            "created": data["created"],
        },
    )
    await db.commit()
    return response(request, data)


@router.delete(
    "/party-fee/payments/{profile_id}",
    response_model=APIResponse[dict],
    summary="撤销某人的某月缴纳记录",
)
async def cancel_payment(
    profile_id: str,
    request: Request,
    period: str = Query(..., max_length=10),
    user: User = Depends(_manage),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = PartyFeeService(db, user)
    data = await service.cancel(profile_id, period)
    await audit_operation(
        db,
        request,
        user,
        action="party_fee_cancel",
        resource_type="party_fee_payment",
        resource_id=f"{profile_id}:{data['period']}",
        data_level="internal",
        new_value={"deleted": True},
    )
    await db.commit()
    return response(request, data)


@router.post("/party-fee/import", response_model=APIResponse[dict], summary="导入党费清单")
async def import_payments(
    request: Request,
    file: UploadFile = File(...),
    dry_run: bool = Form(True),
    user: User = Depends(_manage),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    content = await file.read()
    if not content:
        raise HTTPException(422, "上传的文件是空的")
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(413, "文件超过 5MB，请按月分批导入")
    service = PartyFeeService(db, user)
    try:
        data = await service.import_rows(content, dry_run=dry_run)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not dry_run:
        await audit_operation(
            db,
            request,
            user,
            action="party_fee_import",
            resource_type="party_fee_payment",
            resource_id=file.filename or "",
            data_level="internal",
            new_value={
                "created": data["created"],
                "updated": data["updated"],
                "failed": data["failed"],
            },
        )
        await db.commit()
    return response(request, data)


@router.post("/party-fee/remind", response_model=APIResponse[dict], summary="催缴未缴人员")
async def remind(
    body: RemindRequest,
    request: Request,
    user: User = Depends(_manage),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = PartyFeeService(db, user)
    data = await service.remind(_period(body.period), body.org_unit_id)
    if data.get("sent"):
        await audit_operation(
            db,
            request,
            user,
            action="party_fee_remind",
            resource_type="party_fee_payment",
            resource_id=data["period"],
            data_level="internal",
            new_value={"sent": data["sent"], "skipped": data["skipped"]},
        )
        await db.commit()
    return response(request, data)


@router.get("/party-fee/template", summary="下载党费清单模板")
async def template(user: User = Depends(_manage)) -> Response:
    name = quote("党费缴纳清单模板.csv")
    return Response(
        content=build_template(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=\"party-fee-template.csv\"; filename*=UTF-8''{name}",
            "Cache-Control": "no-store",
        },
    )


@router.get("/party-fee/export.csv", summary="导出党费缴纳台账")
async def export_csv(
    request: Request,
    period: str = Query("", max_length=10),
    user: User = Depends(_query),
    db: AsyncSession = Depends(get_db),
) -> Response:
    period_value = _period(period)
    service = PartyFeeService(db, user)
    overview = await service.overview(period_value)
    roster = await service.roster(period_value)
    totals = overview["totals"]
    meta: list[list[Any]] = [
        ["党费缴纳台账"],
        ["月份", period_value],
        ["范围", overview["scope_label"]],
        ["应缴人数", totals["expected"]],
        ["已缴人数", totals["paid"]],
        ["未缴人数", totals["unpaid"]],
        ["覆盖率", f"{totals['coverage'] * 100:.1f}%"],
        ["实缴金额合计", totals["amount"]],
    ]
    headers = ["姓名", "组织", "阶段", "状态", "金额", "缴纳日期", "方式", "备注"]
    rows = [
        [
            item["name"],
            item["org_name"],
            item["stage_label"],
            "已缴" if item["status"] == "paid" else "未缴",
            item["amount"],
            item["paid_at"][:10],
            item["method"],
            item["note"],
        ]
        for item in roster["items"]
    ]
    await audit_operation(
        db,
        request,
        user,
        action="party_fee_export",
        resource_type="party_fee_payment",
        resource_id=period_value,
        data_level="sensitive",
        new_value=totals,
    )
    await db.commit()
    name = quote(f"党费台账-{period_value}.csv")
    return Response(
        content=csv_document(meta, headers, rows),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=\"party-fee.csv\"; filename*=UTF-8''{name}",
            "Cache-Control": "no-store",
        },
    )


@router.get("/party-fee/my", response_model=APIResponse[dict], summary="本人党费缴纳记录")
async def my_records(
    request: Request,
    user: User = Depends(_self),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = PartyFeeService(db, user)
    return response(request, await service.my_records())


@router.get("/party-fee/methods", response_model=APIResponse[dict], summary="缴纳方式选项")
async def methods(request: Request, user: User = Depends(_query)) -> APIResponse[dict]:
    return response(request, {"items": list(METHODS)})
