"""站内提醒：收发件箱、已读回执与撤回。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.audit import audit_operation
from app.core.security import Permission
from app.db.session import get_db
from app.deps import require_permissions
from app.models.user import User
from app.schemas.common import APIResponse
from app.schemas.internal_notification import SendRequest
from app.services.internal_notification_service import (
    CATEGORY_LABELS,
    InternalNotificationService,
    view,
)

router = APIRouter()
_read = require_permissions(Permission.NOTIFICATION_READ)
_send = require_permissions(Permission.NOTIFICATION_SEND)


def response(request: Request, data: object) -> APIResponse:
    return APIResponse(data=data, trace_id=getattr(request.state, "trace_id", None))


@router.get(
    "/notifications/inbox",
    response_model=APIResponse[dict],
    summary="当前账号的站内提醒收件箱",
)
async def inbox(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(_read),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = InternalNotificationService(db, user)
    items, total, unread = await service.inbox(page=page, page_size=page_size)
    return response(
        request,
        {
            "items": items,
            "total": total,
            "unread": unread,
            "page": page,
            "page_size": page_size,
            "categories": CATEGORY_LABELS,
        },
    )


@router.post(
    "/notifications/{notification_id}/read",
    response_model=APIResponse[dict],
    summary="标记站内提醒为已读",
)
async def mark_read(
    notification_id: str,
    request: Request,
    user: User = Depends(_read),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = InternalNotificationService(db, user)
    item = await service.mark_read(notification_id)
    await db.commit()
    return response(request, item)


@router.get(
    "/notifications/unread",
    response_model=APIResponse[dict],
    summary="当前账号的未读站内提醒数量",
)
async def unread(
    request: Request,
    user: User = Depends(_read),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = InternalNotificationService(db, user)
    return response(request, {"unread": await service.unread_count()})


@router.get(
    "/notifications/recipients",
    response_model=APIResponse[dict],
    summary="发送人管理范围内的站内提醒对象",
)
async def recipients(
    request: Request,
    query: str = Query("", max_length=50),
    limit: int = Query(50, ge=1, le=100),
    user: User = Depends(_send),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = InternalNotificationService(db, user)
    items = await service.recipient_options(query=query, limit=limit)
    return response(request, {"items": items})


@router.get(
    "/notifications/sent",
    response_model=APIResponse[dict],
    summary="当前账号发出的站内提醒",
)
async def sent(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(_send),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = InternalNotificationService(db, user)
    items, total = await service.sent(page=page, page_size=page_size)
    return response(
        request,
        {"items": items, "total": total, "page": page, "page_size": page_size},
    )


@router.post(
    "/notifications",
    response_model=APIResponse[dict],
    summary="发送站内提醒",
)
async def send(
    body: SendRequest,
    request: Request,
    user: User = Depends(_send),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = InternalNotificationService(db, user)
    row = await service.send(
        title=body.title,
        content=body.content,
        category=body.category,
        org_unit_id=body.org_unit_id,
        recipient_id=body.recipient_id,
    )
    await audit_operation(
        db,
        request,
        user,
        action="internal_notification_send",
        resource_type="internal_notification",
        resource_id=str(row.id),
        data_level="internal",
        new_value={
            "title": row.title,
            "category": row.category,
            "org_unit_id": row.org_unit_id,
            "recipient_id": row.recipient_id,
        },
    )
    await db.commit()
    return response(request, view(row))


@router.post(
    "/notifications/{notification_id}/withdraw",
    response_model=APIResponse[dict],
    summary="撤回本人发送的站内提醒",
)
async def withdraw(
    notification_id: str,
    request: Request,
    user: User = Depends(_send),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    service = InternalNotificationService(db, user)
    row = await service.withdraw(notification_id)
    await audit_operation(
        db,
        request,
        user,
        action="internal_notification_withdraw",
        resource_type="internal_notification",
        resource_id=str(row.id),
        data_level="internal",
        new_value={"status": row.status},
    )
    await db.commit()
    return response(request, view(row))
