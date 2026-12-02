"""受控测试数据清理接口的预演、确认和类型校验。"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.api.v1.test_data_cleanup import CleanupRequest, cleanup_test_data
from app.models.meeting import MeetingRecord
from app.models.member import MemberMaterial
from app.models.user import User, UserRole


def _meeting() -> MeetingRecord:
    return MeetingRecord(
        id="meeting-1",
        tenant_id="school-1",
        org_unit_id="branch-1",
        activity_type="branch_meeting",
        title="测试会议",
        scheduled_on=datetime(2026, 11, 1).date(),
        review_status="draft",
        created_at=datetime(2026, 11, 1, 9, 0),
        updated_at=datetime(2026, 11, 1, 9, 0),
        is_deleted=False,
    )


def _request() -> SimpleNamespace:
    return SimpleNamespace(state=SimpleNamespace(trace_id="trace-1"))


class FakeDb:
    """只实现清理接口用到的会话方法；add 必须保持同步。"""

    def __init__(self, record):
        self.record = record
        self.added = []
        self.committed = False
        self.result = MagicMock()
        self.result.scalar_one_or_none.return_value = record

    async def execute(self, statement):
        del statement
        return self.result

    def add(self, instance):
        self.added.append(instance)

    async def flush(self):
        return None

    async def commit(self):
        self.committed = True


def _db(record) -> FakeDb:
    return FakeDb(record)


@pytest.mark.asyncio
async def test_preview_does_not_write_and_confirm_soft_deletes():
    record = _meeting()
    db = _db(record)
    user = User(
        id="admin-1",
        tenant_id="PLATFORM_TENANT",
        name="平台管理员",
        role=UserRole.SYSTEM_ADMIN,
    )
    body = CleanupRequest(
        record_type="meeting",
        record_id="meeting-1",
        reason="清理体验测试数据",
    )

    with patch("app.api.v1.test_data_cleanup.is_platform_admin", AsyncMock(return_value=True)):
        preview = await cleanup_test_data(body, _request(), user, db)

    assert preview.data["preview"] is True
    assert preview.data["record"]["title"] == "测试会议"
    assert record.is_deleted is False
    assert db.committed is False

    body.confirm = True
    with patch("app.api.v1.test_data_cleanup.is_platform_admin", AsyncMock(return_value=True)):
        cleaned = await cleanup_test_data(body, _request(), user, db)

    assert cleaned.data["preview"] is False
    assert cleaned.data["record"]["is_deleted"] is True
    assert record.is_deleted is True
    assert db.committed is True


@pytest.mark.asyncio
async def test_record_type_must_match_personal_or_development_material():
    material = MemberMaterial(
        id="material-1",
        tenant_id="school-1",
        profile_id="profile-1",
        user_id="member-1",
        material_type="思想汇报",
        title="思想汇报",
        review_status="submitted",
        created_at=datetime(2026, 11, 1, 9, 0),
        updated_at=datetime(2026, 11, 1, 9, 0),
        is_deleted=False,
    )
    user = User(
        id="admin-1",
        tenant_id="PLATFORM_TENANT",
        name="平台管理员",
        role=UserRole.SYSTEM_ADMIN,
    )
    body = CleanupRequest(
        record_type="development_material",
        record_id="material-1",
        reason="清理体验测试数据",
    )

    with patch("app.api.v1.test_data_cleanup.is_platform_admin", AsyncMock(return_value=True)):
        with pytest.raises(HTTPException) as raised:
            await cleanup_test_data(body, _request(), user, _db(material))

    assert raised.value.status_code == 422


@pytest.mark.asyncio
async def test_non_platform_admin_is_rejected():
    user = User(
        id="school-admin-1",
        tenant_id="school-1",
        name="学校管理员",
        role=UserRole.SYSTEM_ADMIN,
    )
    body = CleanupRequest(
        record_type="meeting",
        record_id="meeting-1",
        reason="清理体验测试数据",
    )

    with patch("app.api.v1.test_data_cleanup.is_platform_admin", AsyncMock(return_value=False)):
        with pytest.raises(HTTPException) as raised:
            await cleanup_test_data(body, _request(), user, _db(_meeting()))

    assert raised.value.status_code == 403
