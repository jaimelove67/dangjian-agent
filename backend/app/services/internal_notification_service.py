"""站内提醒服务：按组织或个人定向发送，按登录账号记录已读。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.internal_notification import InternalNotification, InternalNotificationRead
from app.models.user import User, UserRole
from app.services.org_scope import knowledge_org_ids, visible_org_units

CATEGORY_LABELS = {
    "reminder": "工作提醒",
    "study": "学习提醒",
    "meeting": "会议提醒",
    "material": "材料提醒",
    "other": "其他",
}
SENDER_ROLES = {
    UserRole.SCHOOL_ADMIN,
    UserRole.DEPARTMENT_ADMIN,
    UserRole.BRANCH_SECRETARY,
    UserRole.ORGANIZER,
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def view(
    row: InternalNotification,
    *,
    read_at: datetime | None = None,
    read_count: int | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": str(row.id),
        "title": row.title,
        "content": row.content,
        "category": row.category,
        "category_label": CATEGORY_LABELS.get(row.category, row.category),
        "sender_name": row.sender_name,
        "org_unit_id": row.org_unit_id,
        "recipient_id": row.recipient_id,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "read_at": read_at.isoformat() if read_at else None,
    }
    if read_count is not None:
        result["read_count"] = read_count
    return result


class InternalNotificationService:
    def __init__(self, db: AsyncSession, user: User) -> None:
        self.db = db
        self.user = user

    def _require_sender(self) -> None:
        if self.user.role == UserRole.SYSTEM_ADMIN:
            raise HTTPException(403, "平台管理员不发送学校站内提醒")
        if self.user.role not in SENDER_ROLES:
            raise HTTPException(403, "当前账号无权发送站内提醒")

    async def _visible_org_ids(self) -> set[str]:
        return {str(org.id) for org in await visible_org_units(self.db, self.user)}

    async def _reader_conditions(self) -> list[Any]:
        chain = await knowledge_org_ids(self.db, self.user)
        if not chain and self.user.org_unit_id:
            chain = [str(self.user.org_unit_id)]
        return [
            InternalNotification.tenant_id == str(self.user.tenant_id),
            InternalNotification.is_deleted.is_(False),
            InternalNotification.status == "sent",
            or_(
                InternalNotification.org_unit_id.in_(chain),
                InternalNotification.recipient_id == str(self.user.id),
            ),
        ]

    async def unread_count(self) -> int:
        conditions = await self._reader_conditions()
        return (
            await self.db.scalar(
                select(func.count(InternalNotification.id))
                .outerjoin(
                    InternalNotificationRead,
                    and_(
                        InternalNotificationRead.notification_id == InternalNotification.id,
                        InternalNotificationRead.user_id == str(self.user.id),
                        InternalNotificationRead.tenant_id == str(self.user.tenant_id),
                    ),
                )
                .where(*conditions, InternalNotificationRead.id.is_(None))
            )
        ) or 0

    async def recipient_options(self, *, query: str = "", limit: int = 50) -> list[dict]:
        """发送人管理范围内的可选提醒对象；只回姓名与组织。"""
        self._require_sender()
        orgs = await visible_org_units(self.db, self.user)
        names = {str(org.id): org.name for org in orgs}
        if not names:
            return []
        conditions = [
            User.tenant_id == str(self.user.tenant_id),
            User.org_unit_id.in_(list(names)),
            User.is_active.is_(True),
            User.is_deleted.is_(False),
        ]
        if query.strip():
            keyword = f"%{query.strip()}%"
            conditions.append(or_(User.name.ilike(keyword), User.username.ilike(keyword)))
        rows = list(
            (
                await self.db.execute(
                    select(User).where(*conditions).order_by(User.name).limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return [
            {
                "id": str(row.id),
                "name": row.name,
                "org_unit_id": row.org_unit_id,
                "org_unit_name": names.get(str(row.org_unit_id), ""),
            }
            for row in rows
        ]

    async def send(
        self,
        *,
        title: str,
        content: str,
        category: str = "reminder",
        org_unit_id: str | None = None,
        recipient_id: str | None = None,
    ) -> InternalNotification:
        """发送一条站内提醒；组织与个人受众二选一。"""
        self._require_sender()
        if org_unit_id and recipient_id:
            raise HTTPException(422, "组织受众与个人受众只能选择一种")
        visible = await self._visible_org_ids()
        if recipient_id:
            target = (
                await self.db.execute(
                    select(User).where(
                        User.id == recipient_id,
                        User.tenant_id == str(self.user.tenant_id),
                        User.is_active.is_(True),
                        User.is_deleted.is_(False),
                    )
                )
            ).scalar_one_or_none()
            if target is None:
                raise HTTPException(404, "提醒对象不存在或不属于本校")
            if str(target.org_unit_id or "") not in visible:
                raise HTTPException(403, "提醒对象不在当前账号的管理范围")
        else:
            org_unit_id = org_unit_id or str(self.user.org_unit_id or "")
            if not org_unit_id or org_unit_id not in visible:
                raise HTTPException(403, "请选择管理范围内的有效组织")
        row = InternalNotification(
            tenant_id=str(self.user.tenant_id),
            sender_id=str(self.user.id),
            sender_name=self.user.name or "",
            org_unit_id=org_unit_id,
            recipient_id=recipient_id,
            title=title,
            content=content,
            category=category,
            status="sent",
        )
        self.db.add(row)
        await self.db.flush()
        return row

    async def inbox(self, *, page: int = 1, page_size: int = 20) -> tuple[list[dict], int, int]:
        conditions = await self._reader_conditions()
        total = (
            await self.db.scalar(select(func.count(InternalNotification.id)).where(*conditions))
        ) or 0
        unread = (
            await self.db.scalar(
                select(func.count(InternalNotification.id))
                .outerjoin(
                    InternalNotificationRead,
                    and_(
                        InternalNotificationRead.notification_id == InternalNotification.id,
                        InternalNotificationRead.user_id == str(self.user.id),
                        InternalNotificationRead.tenant_id == str(self.user.tenant_id),
                    ),
                )
                .where(*conditions, InternalNotificationRead.id.is_(None))
            )
        ) or 0
        rows = (
            await self.db.execute(
                select(InternalNotification, InternalNotificationRead.read_at)
                .outerjoin(
                    InternalNotificationRead,
                    and_(
                        InternalNotificationRead.notification_id == InternalNotification.id,
                        InternalNotificationRead.user_id == str(self.user.id),
                        InternalNotificationRead.tenant_id == str(self.user.tenant_id),
                    ),
                )
                .where(*conditions)
                .order_by(InternalNotification.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        return [view(row, read_at=read_at) for row, read_at in rows], int(total), int(unread)

    async def mark_read(self, notification_id: str) -> dict[str, Any]:
        conditions = await self._reader_conditions()
        row = (
            await self.db.execute(
                select(InternalNotification).where(
                    *conditions, InternalNotification.id == notification_id
                )
            )
        ).scalar_one_or_none()
        if row is None:
            raise HTTPException(404, "站内提醒不存在或不在当前账号范围")
        receipt = (
            await self.db.execute(
                select(InternalNotificationRead).where(
                    InternalNotificationRead.tenant_id == str(self.user.tenant_id),
                    InternalNotificationRead.notification_id == notification_id,
                    InternalNotificationRead.user_id == str(self.user.id),
                )
            )
        ).scalar_one_or_none()
        if receipt is None:
            receipt = InternalNotificationRead(
                tenant_id=str(self.user.tenant_id),
                notification_id=notification_id,
                user_id=str(self.user.id),
                read_at=utc_now(),
            )
            self.db.add(receipt)
            await self.db.flush()
        return view(row, read_at=receipt.read_at)

    async def sent(self, *, page: int = 1, page_size: int = 20) -> tuple[list[dict], int]:
        self._require_sender()
        conditions = (
            InternalNotification.tenant_id == str(self.user.tenant_id),
            InternalNotification.sender_id == str(self.user.id),
            InternalNotification.is_deleted.is_(False),
        )
        total = (
            await self.db.scalar(select(func.count(InternalNotification.id)).where(*conditions))
        ) or 0
        rows = list(
            (
                await self.db.execute(
                    select(InternalNotification)
                    .where(*conditions)
                    .order_by(InternalNotification.created_at.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        ids = [str(row.id) for row in rows]
        counts: dict[str, int] = {}
        if ids:
            counts = {
                str(notification_id): int(count)
                for notification_id, count in (
                    await self.db.execute(
                        select(
                            InternalNotificationRead.notification_id,
                            func.count(InternalNotificationRead.id),
                        )
                        .where(
                            InternalNotificationRead.tenant_id == str(self.user.tenant_id),
                            InternalNotificationRead.notification_id.in_(ids),
                        )
                        .group_by(InternalNotificationRead.notification_id)
                    )
                ).all()
            }
        return (
            [view(row, read_count=counts.get(str(row.id), 0)) for row in rows],
            int(total),
        )

    async def withdraw(self, notification_id: str) -> InternalNotification:
        row = (
            await self.db.execute(
                select(InternalNotification).where(
                    InternalNotification.id == notification_id,
                    InternalNotification.tenant_id == str(self.user.tenant_id),
                    InternalNotification.is_deleted.is_(False),
                )
            )
        ).scalar_one_or_none()
        if row is None:
            raise HTTPException(404, "站内提醒不存在")
        if row.sender_id != str(self.user.id) and self.user.role != UserRole.SCHOOL_ADMIN:
            raise HTTPException(403, "只能撤回本人发送的站内提醒")
        if row.status != "sent":
            raise HTTPException(409, "当前提醒不能撤回")
        row.status = "withdrawn"
        row.withdrawn_at = utc_now()
        row.withdrawn_by = str(self.user.id)
        await self.db.flush()
        return row
