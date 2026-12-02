"""参会台账：扫码事实、人工裁定、出勤口径与导出的回归测试。

用 SQLite ORM + 真实 HTTP 路由验证，不连外部服务。重点锁三件事：
1. 人工裁定优先于扫码，但"已扫码却被判缺席"只提示冲突、不自动改判；
2. 请假计入应到、不计入实到，出勤率不会因请假而虚高；
3. 没有真正用起来的会议不改口径——只有"有签到码且有记录"的会议才按台账统计，
   否则历史出勤率会被清零。
"""

from datetime import date, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.v1 import signin
from app.db.base import Base
from app.db.session import get_db
from app.deps import get_current_user
from app.models.audit import AuditLog
from app.models.meeting import MeetingRecord
from app.models.meeting_signin import MeetingAttendanceMark, MeetingSignin, MeetingSigninCode
from app.models.org import OrgUnit
from app.models.user import User, UserRole
from app.services.signin_ledger import attended_map

pytestmark = pytest.mark.integration


class AsyncAdapter:
    """以真实同步 SQLite Session 执行测试中的异步路由。"""

    def __init__(self, session):
        self.session = session

    async def execute(self, statement):
        return self.session.execute(statement)

    def add(self, instance):
        self.session.add(instance)

    async def flush(self):
        self.session.flush()

    async def commit(self):
        self.session.commit()

    async def rollback(self):
        self.session.rollback()


def actor(identifier="ledger-secretary", role=UserRole.BRANCH_SECRETARY, tenant="tenant-a"):
    return User(
        id=identifier,
        username=identifier,
        name="合成支部书记",
        role=role,
        tenant_id=tenant,
        org_unit_id="branch-a",
        is_active=True,
        is_deleted=False,
    )


ROSTER = [
    {"participant_id": "p-1", "name": "准时甲"},
    {"participant_id": "p-2", "name": "迟到乙"},
    {"participant_id": "p-3", "name": "请假丙"},
    {"participant_id": "p-4", "name": "缺席丁"},
]


@pytest.fixture
def workspace():
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    event.listen(
        engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON")
    )
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            OrgUnit.__table__,
            MeetingRecord.__table__,
            MeetingSigninCode.__table__,
            MeetingSignin.__table__,
            MeetingAttendanceMark.__table__,
            AuditLog.__table__,
        ],
    )
    with Session(engine, expire_on_commit=False) as session:
        for identifier, tenant, org, role in [
            ("ledger-secretary", "tenant-a", "branch-a", UserRole.BRANCH_SECRETARY),
            ("ledger-other", "tenant-a", "branch-b", UserRole.BRANCH_SECRETARY),
            ("ledger-organizer", "tenant-a", "branch-a", UserRole.ORGANIZER),
            ("ledger-member", "tenant-a", "branch-a", UserRole.MEMBER),
        ]:
            session.add(
                User(
                    id=identifier,
                    username=identifier,
                    name="合成支部书记",
                    password_hash="synthetic",
                    role=role,
                    tenant_id=tenant,
                    org_unit_id=org,
                    is_active=True,
                )
            )
        session.flush()
        for org, tenant in [
            ("branch-a", "tenant-a"),
            ("branch-b", "tenant-a"),
            ("branch-foreign", "tenant-b"),
        ]:
            session.add(
                OrgUnit(
                    id=org,
                    tenant_id=tenant,
                    name=org,
                    org_type="branch",
                    path=f"/{org}",
                    is_active=True,
                )
            )
        session.flush()
        session.add(
            MeetingRecord(
                id="meeting-a",
                tenant_id="tenant-a",
                org_unit_id="branch-a",
                activity_type="branch_member_meeting",
                title="支部大会",
                scheduled_on=date(2026, 12, 1),
                held_on=date(2026, 12, 1),
                host="合成主持人",
                participants=[dict(item) for item in ROSTER],
                source_doc_ids=[],
                sources=[],
                context={},
                minutes={"items": []},
                review_status="approved",
                revision=1,
            )
        )
        session.add(
            MeetingRecord(
                id="meeting-b",
                tenant_id="tenant-a",
                org_unit_id="branch-b",
                activity_type="branch_member_meeting",
                title="别支部大会",
                scheduled_on=date(2026, 12, 1),
                held_on=date(2026, 12, 1),
                host="合成主持人",
                participants=[{"participant_id": "q-1", "name": "别支部甲"}],
                source_doc_ids=[],
                sources=[],
                context={},
                minutes={"items": []},
                review_status="approved",
                revision=1,
            )
        )
        # 签到码存在但一条记录都没有：不应改变出勤口径
        session.add(
            MeetingRecord(
                id="meeting-idle",
                tenant_id="tenant-a",
                org_unit_id="branch-a",
                activity_type="branch_member_meeting",
                title="未使用扫码的会议",
                scheduled_on=date(2026, 11, 1),
                held_on=date(2026, 11, 1),
                host="合成主持人",
                participants=[
                    {"participant_id": "p-1", "name": "准时甲", "attended": True},
                    {"participant_id": "p-4", "name": "缺席丁", "attended": False},
                ],
                source_doc_ids=[],
                sources=[],
                context={},
                minutes={"items": []},
                review_status="approved",
                revision=1,
            )
        )
        session.flush()
        session.add(
            MeetingSigninCode(
                tenant_id="tenant-a",
                meeting_id="meeting-a",
                code="ABC234",
                enabled=True,
                created_by="ledger-secretary",
                note="",
            )
        )
        session.add(
            MeetingSigninCode(
                tenant_id="tenant-a",
                meeting_id="meeting-idle",
                code="IDLE23",
                enabled=True,
                created_by="ledger-secretary",
                note="",
            )
        )
        session.commit()
        state = SimpleNamespace(user=actor(), db=AsyncAdapter(session), session=session)
        application = FastAPI()
        application.include_router(signin.router, prefix="/api/v1")
        application.dependency_overrides[get_current_user] = lambda: state.user

        async def database():
            try:
                yield state.db
                session.commit()
            except Exception:
                session.rollback()
                raise

        application.dependency_overrides[get_db] = database
        with TestClient(application) as client:
            state.client = client
            yield state
    engine.dispose()


def add_signin(workspace, participant_id, name, when=None, meeting_id="meeting-a", source="qr"):
    workspace.session.add(
        MeetingSignin(
            tenant_id="tenant-a",
            meeting_id=meeting_id,
            code="ABC234",
            participant_id=participant_id,
            user_id="",
            name=name,
            phone_tail="",
            org_name="合成支部",
            signed_at=when or datetime(2026, 12, 1, 1, 0, 0),
            client_ip="",
            device="",
            source=source,
        )
    )
    workspace.session.commit()


def ledger(workspace, meeting_id="meeting-a"):
    response = workspace.client.get(f"/api/v1/signin/m/{meeting_id}/ledger")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def mark(workspace, participant_id, kind, note="", meeting_id="meeting-a"):
    response = workspace.client.post(
        f"/api/v1/signin/m/{meeting_id}/marks",
        json={"participant_id": participant_id, "kind": kind, "note": note},
    )
    return response


def status_of(data, participant_id):
    for item in data["members"]:
        if item["participant_id"] == participant_id:
            return item
    raise AssertionError(f"台账缺少 {participant_id}")


def test_ledger_counts_present_late_leave_and_absent(workspace):
    """一人一结论：扫码为已签到，人工裁定优先，请假不计入实到。"""
    add_signin(workspace, "p-1", "准时甲")
    assert mark(workspace, "p-2", "late", "迟到 10 分钟").status_code == 200
    assert mark(workspace, "p-3", "leave", "家中有事请假").status_code == 200

    data = ledger(workspace)
    summary = data["summary"]
    assert summary["expected"] == 4
    assert summary["present"] == 1
    assert summary["late"] == 1
    assert summary["leave"] == 1
    assert summary["absent"] == 1
    # 实到 = 签到 + 迟到，请假与缺席不计
    assert summary["attended"] == 2
    assert summary["rate"] == 50.0
    assert status_of(data, "p-1")["source"] == "signin"
    assert status_of(data, "p-2")["status_label"] == "迟到"
    assert status_of(data, "p-3")["mark_note"] == "家中有事请假"
    assert status_of(data, "p-4")["status"] == "absent"


def test_mark_outside_roster_is_rejected(workspace):
    """名单外的人不能裁定出勤，避免用假 participant_id 造出出席。"""
    response = mark(workspace, "not-in-roster", "manual")
    assert response.status_code == 422
    assert "名单" in response.json()["detail"]


def test_cancelling_a_mark_falls_back_to_scan_fact(workspace):
    """撤销裁定后回到扫码事实，不留残影。"""
    add_signin(workspace, "p-2", "迟到乙")
    assert mark(workspace, "p-2", "leave").status_code == 200
    assert status_of(ledger(workspace), "p-2")["status"] == "leave"

    response = workspace.client.delete("/api/v1/signin/m/meeting-a/marks/p-2")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert status_of(data, "p-2")["status"] == "present"
    assert data["summary"]["leave"] == 0


def test_scan_conflicting_with_absent_mark_is_flagged_not_overridden(workspace):
    """已扫码却被标缺席：保留人工裁定，但打冲突标记让人复核，不替支书改判。"""
    add_signin(workspace, "p-4", "缺席丁")
    assert mark(workspace, "p-4", "absent", "未到会").status_code == 200
    item = status_of(ledger(workspace), "p-4")
    assert item["status"] == "absent"
    assert item["conflict"] is True


def test_guest_signin_is_listed_separately(workspace):
    """名单外扫码按列席登记，不进应到分母。"""
    add_signin(workspace, "", "列席戊", source="qr")
    data = ledger(workspace)
    assert data["summary"]["expected"] == 4
    assert data["summary"]["guest"] == 1
    assert [item["name"] for item in data["guests"]] == ["列席戊"]


def test_ledger_export_is_bom_csv_with_meta_and_rows(workspace):
    add_signin(workspace, "p-1", "准时甲")
    response = workspace.client.get("/api/v1/signin/m/meeting-a/ledger.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    body = response.content
    assert body.startswith(b"\xef\xbb\xbf")
    text = body.decode("utf-8-sig")
    assert "会议名称" in text
    assert "统计口径" in text
    assert "准时甲" in text
    assert "缺席丁" in text


def test_cross_branch_meeting_is_not_visible(workspace):
    """只校验登录与权限、不校验组织范围的话，别支部能直接读到名单。"""
    response = workspace.client.get("/api/v1/signin/m/meeting-b/ledger")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_attended_map_only_applies_to_meetings_that_used_signin(workspace):
    """口径保护：码在但没用起来的会议不算，否则历史出勤率会被清零。"""
    add_signin(workspace, "p-1", "准时甲")
    assert mark(workspace, "p-3", "leave").status_code == 200

    meetings = (
        workspace.session.query(MeetingRecord).filter(MeetingRecord.id.in_(["meeting-a", "meeting-idle"])).all()
    )
    result = await attended_map(workspace.db, meetings)
    assert result == {"meeting-a": {"p-1"}}


@pytest.mark.asyncio
async def test_attended_map_counts_late_and_manual_but_not_leave(workspace):
    add_signin(workspace, "p-1", "准时甲")
    assert mark(workspace, "p-2", "late").status_code == 200
    assert mark(workspace, "p-3", "leave").status_code == 200
    assert mark(workspace, "p-4", "manual", "现场补录").status_code == 200

    meeting = workspace.session.get(MeetingRecord, "meeting-a")
    result = await attended_map(workspace.db, [meeting])
    assert result["meeting-a"] == {"p-1", "p-2", "p-4"}


def test_organizer_can_run_the_ledger_of_own_branch(workspace):
    """组织委员按支部登记口径操作：能裁定、能读本支部台账。"""
    workspace.user = actor("ledger-organizer", UserRole.ORGANIZER)
    assert mark(workspace, "p-2", "late").status_code == 200
    response = workspace.client.get("/api/v1/signin/m/meeting-a/ledger")
    assert response.status_code == 200
    assert response.json()["data"]["summary"]["late"] == 1


def test_member_cannot_read_ledger_or_change_attendance(workspace):
    """普通党员只能看自己的进度，不能读全支部台账，也不能替别人裁定出勤。"""
    workspace.user = actor("ledger-member", UserRole.MEMBER)
    assert workspace.client.get("/api/v1/signin/m/meeting-a/ledger").status_code == 403
    assert mark(workspace, "p-1", "manual").status_code == 403
    assert (
        workspace.client.get("/api/v1/signin/m/meeting-a/ledger.csv").status_code == 403
    )


def test_ledger_reports_activity_type_in_chinese(workspace):
    """台账抬头不能出现 branch_member_meeting 这种内部枚举值。"""
    assert ledger(workspace)["activity_type_label"] == "支部大会"
