"""学校《培养考察登记表》栏目映射 API。

三个端点，用途分明：

- ``GET  /member-full/form-mapping``：读映射 + 38 项归属栏目（支部书记及以上即可看，
  因为支部要照着填表）；
- ``PUT  /member-full/form-mapping``：维护映射，**限学校管理员**——表结构是学校定的，
  支部各自改会把同一所学校的对照改乱；
- ``GET  /member-full/form-mapping/export.csv``：导出对照表，交给学校离线补栏目名。

写操作带 ``expected_revision``（首次创建传 0），并发时返回 409 而不是后写覆盖先写。
映射只做"材料→栏目"对照，系统不代填登记表内容。
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.audit import audit_operation
from app.core.security import Permission
from app.db.session import get_db
from app.deps import require_permissions, require_roles
from app.models.user import User, UserRole
from app.schemas.common import APIResponse
from app.services.development_form_mapping_service import (
    MappingConflict,
    MappingValidationError,
    load_payload,
    save_mapping,
    to_csv,
)

router = APIRouter()

_query = require_permissions(Permission.MEMBER_QUERY)
_school_admin = require_roles(UserRole.SYSTEM_ADMIN, UserRole.SCHOOL_ADMIN)


def response(request: Request, data: object) -> APIResponse:
    return APIResponse(data=data, trace_id=getattr(request.state, "trace_id", None))


class FormColumn(BaseModel):
    id: str = Field("", max_length=20)
    label: str = Field(..., min_length=1, max_length=100)
    codes: list[str] = Field(default_factory=list)
    note: str = Field("", max_length=500)


class FormMappingUpdate(BaseModel):
    form_name: str = Field("", max_length=200)
    form_issuer: str = Field("", max_length=200)
    note: str = Field("", max_length=500)
    columns: list[FormColumn] = Field(default_factory=list)
    expected_revision: int = Field(..., ge=0)


@router.get(
    "/member-full/form-mapping",
    response_model=APIResponse[dict],
    summary="查看学校培养考察登记表栏目映射",
)
async def read_mapping(
    request: Request,
    user: User = Depends(_query),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    payload = await load_payload(db, str(user.tenant_id))
    return response(request, payload)


@router.put(
    "/member-full/form-mapping",
    response_model=APIResponse[dict],
    summary="保存学校培养考察登记表栏目映射",
)
async def write_mapping(
    body: FormMappingUpdate,
    request: Request,
    user: User = Depends(_school_admin),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        payload = await save_mapping(
            db,
            tenant_id=str(user.tenant_id),
            actor_id=str(user.id),
            form_name=body.form_name,
            form_issuer=body.form_issuer,
            note=body.note,
            columns=[column.model_dump() for column in body.columns],
            expected_revision=body.expected_revision,
        )
    except MappingConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except MappingValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    await audit_operation(
        db,
        request,
        user,
        action="development_form_mapping_save",
        resource_type="development_form_mapping",
        resource_id=str(user.tenant_id),
        data_level="internal",
        new_value={
            "revision": payload["revision"],
            "form_name": payload["form_name"],
            "columns": len(payload["columns"]),
            "coverage": payload["coverage"],
        },
    )
    await db.commit()
    return response(request, payload)


@router.get("/member-full/form-mapping/export.csv", summary="导出登记表栏目对照表")
async def export_mapping(
    request: Request,
    user: User = Depends(_query),
    db: AsyncSession = Depends(get_db),
) -> Response:
    payload = await load_payload(db, str(user.tenant_id))
    await audit_operation(
        db,
        request,
        user,
        action="development_form_mapping_export",
        resource_type="development_form_mapping",
        resource_id=str(user.tenant_id),
        data_level="internal",
        new_value=payload["coverage"],
    )
    await db.commit()
    name = quote(f"培养考察登记表对照-{payload['coverage']['mapped']}of38.csv")
    return Response(
        content=to_csv(payload),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"development-form-mapping.csv\"; filename*=UTF-8''{name}"
            ),
            "Cache-Control": "no-store",
        },
    )
