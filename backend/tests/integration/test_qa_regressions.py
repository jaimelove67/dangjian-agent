"""正式问答入口的拒答、引用与分级回归，不调用外部模型。"""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.chains.session import QATurn
from app.db.session import get_db
from app.deps import get_current_tenant, get_current_user
from app.llm.base import DataLevel
from app.llm.service import ModelService
from app.main import app
from app.models.qa_session import QASession
from app.models.user import User, UserRole
from app.rag.retrieval.base import RetrievalResult
from app.rag.retrieval.hybrid import HybridRetriever
from app.services.qa_personal_context import PersonalContext
from app.services.qa_scope_context import build_scope_context


@pytest.fixture
def qa_client(monkeypatch):
    user = User(
        id="qa-user",
        username="qa-user",
        name="测试用户",
        tenant_id="qa-tenant",
        role=UserRole.MEMBER,
        is_active=True,
    )

    @asynccontextmanager
    async def begin_nested():
        yield

    db = SimpleNamespace(
        add=lambda _: None, flush=AsyncMock(), commit=AsyncMock(), begin_nested=begin_nested
    )
    retrieve = AsyncMock(return_value=[])
    generate = AsyncMock(return_value=SimpleNamespace(content="第一条要求提交申请。[1]"))
    monkeypatch.setattr(HybridRetriever, "retrieve", retrieve)
    monkeypatch.setattr(ModelService, "generate", generate)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_current_tenant] = lambda: user.tenant_id
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield TestClient(app), retrieve, generate
    finally:
        app.dependency_overrides.clear()


def chunk(score=0.9):
    return RetrievalResult(
        "chunk-1",
        "第一条 要求提交申请。",
        score,
        "DOC-QA-1",
        article="第一条",
        metadata={
            "title": "合成制度",
            "issuer": "测试单位",
            "file_name": "synthetic.txt",
            "visibility": "school",
            "security_level": "internal",
            "effective_date": "2020-01-01",
        },
    )


def test_followup_is_rewritten_before_real_retrieval(qa_client, monkeypatch):
    client, retrieve, generate = qa_client
    history = [QATurn.create("积极分子需要培养多久？", "至少一年。")]
    store = SimpleNamespace(get_history=AsyncMock(return_value=history), append_turn=AsyncMock())
    monkeypatch.setattr("app.api.v1.qa._session_store", lambda _: store)
    generate.return_value = SimpleNamespace(content="积极分子培养期需要多久？")
    response = client.post(
        "/api/v1/qa", json={"question": "它需要多久？", "session_id": "followup"}
    )
    assert response.status_code == 200
    assert retrieve.await_args.args[0] == "积极分子培养期需要多久？"
    rewrite_calls = [
        call for call in generate.await_args_list if call.kwargs["task_type"].value == "rewrite"
    ]
    assert rewrite_calls
    assert "积极分子需要培养多久" in rewrite_calls[0].kwargs["prompt"]


def test_sensitive_history_is_blocked_before_rewrite_model(qa_client, monkeypatch):
    client, retrieve, generate = qa_client
    history = [QATurn.create("合成普通问题", "合成旧记录手机号 13900000000")]
    store = SimpleNamespace(get_history=AsyncMock(return_value=history), append_turn=AsyncMock())
    monkeypatch.setattr("app.api.v1.qa._session_store", lambda _: store)
    response = client.post(
        "/api/v1/qa", json={"question": "它需要多久？", "session_id": "dirty-history"}
    )
    assert response.status_code == 403
    generate.assert_not_awaited()
    retrieve.assert_not_awaited()


def test_low_evidence_returns_advisory_without_citations(qa_client):
    client, retrieve, generate = qa_client
    retrieve.return_value = [chunk(0.1)]
    response = client.post("/api/v1/qa", json={"question": "申请需要什么材料？"})
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["answer_kind"] == "advisory"
    assert data["refused"] is False
    assert data["citations"] == []
    assert "办理参考" in data["answer"] or "未检索到" in data["answer"]
    assert generate.await_count >= 1


def test_admin_question_uses_content_level_not_role_clearance(qa_client):
    client, retrieve, generate = qa_client
    app.dependency_overrides[get_current_user]().role = UserRole.SYSTEM_ADMIN
    retrieve.return_value = [chunk()]
    response = client.post("/api/v1/qa", json={"question": "申请需要什么材料？"})
    assert response.status_code == 200
    assert generate.await_args.kwargs["data_level"] == DataLevel.INTERNAL


def test_role_scope_is_in_prompt_and_response_without_personal_switch(qa_client):
    """角色权限上下文始终生效；关闭“参考我的资料”只影响本人档案，不影响角色范围。"""
    client, retrieve, generate = qa_client
    retrieve.return_value = [chunk()]
    response = client.post(
        "/api/v1/qa", json={"question": "申请需要什么材料？", "include_personal": False}
    )
    assert response.status_code == 200
    prompt = generate.await_args.kwargs["prompt"]
    assert "当前账号角色与权限范围" in prompt
    assert "角色：普通党员" in prompt
    assert "不得声称当前账号可以直接操作" in prompt
    assert "[本人档案]" not in prompt
    data = response.json()["data"]
    assert data["access_context"]["role"] == "member"
    assert data["access_context"]["business_scope"] == "self"
    assert data["access_context"]["knowledge_scope_labels"] == ["公开制度", "学校制度"]


def test_answer_is_stamped_with_version_fingerprint_and_citation_revision(qa_client):
    """SEC-11：回答产生时留痕提示词 / 工作流版本，引用带被引文档修订号（事后可追溯）。"""
    client, retrieve, generate = qa_client
    retrieved = chunk()
    retrieved.metadata["content_revision"] = 2
    retrieve.return_value = [retrieved]
    db = app.dependency_overrides[get_db]()
    saved = []
    db.add = saved.append
    response = client.post("/api/v1/qa", json={"question": "申请需要什么材料？"})
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["versions"]["prompt"]["qa"] == "v1"
    assert data["versions"]["prompt"]["rewrite"] == "v1"
    assert data["versions"]["workflow"] == {"WF-03": "wf-03/1", "WF-04": "wf-04/1"}
    assert data["versions"]["context"] == {"role": "v1", "format": "v1"}
    # 同一个会话也承载审计写入，这里只看问答记录本身
    record = next(item for item in saved if isinstance(item, QASession))
    # 落库的就是回答那一刻的指纹：留着将来按当前配置倒推就不是留痕了
    assert record.versions == data["versions"]
    # 角色与范围快照随回答一起保存，后续角色调整不改变旧回答
    assert data["access_context"]["role"] == "member"
    assert data["access_context"]["role_label"] == "普通党员"
    assert record.access_context == data["access_context"]
    # 知识库版本跟着引用走：这条答案引的是第 2 版
    assert data["citations"][0]["content_revision"] == 2
    assert record.citations[0]["content_revision"] == 2


def test_public_hint_cannot_send_personal_question_to_cloud(qa_client):
    client, retrieve, generate = qa_client
    response = client.post(
        "/api/v1/qa", json={"question": "合成手机号 13900000000", "data_level": "public"}
    )
    assert response.status_code == 403
    # 硬拦截必须给出可执行出路，而不是只回“无法处理”（T-WF02-13 / WF-04 契约）
    assert "本地模型" in response.json()["message"]
    retrieve.assert_not_awaited()
    generate.assert_not_awaited()


def test_declared_classified_is_refused_with_manual_path(qa_client):
    client, retrieve, generate = qa_client
    response = client.post(
        "/api/v1/qa", json={"question": "合成普通问题", "data_level": "classified"}
    )
    assert response.status_code == 403
    assert "线下人工" in response.json()["message"]
    retrieve.assert_not_awaited()
    generate.assert_not_awaited()


def test_sensitive_source_is_blocked_before_generation(qa_client):
    client, retrieve, generate = qa_client
    source = chunk()
    source.metadata["security_level"] = "sensitive"
    retrieve.return_value = [source]
    response = client.post("/api/v1/qa", json={"question": "合成普通制度问题"})
    assert response.status_code == 403
    generate.assert_not_awaited()


@pytest.mark.parametrize("field", ["title", "issuer", "doc_number", "article"])
def test_personal_source_metadata_is_blocked_before_generation(qa_client, field):
    client, retrieve, generate = qa_client
    source = chunk()
    source.metadata["security_level"] = "public"
    if field == "article":
        source.article = "合成个人材料 13900000000"
    else:
        source.metadata[field] = "合成个人材料 13900000000"
    retrieve.return_value = [source]
    response = client.post("/api/v1/qa", json={"question": "合成普通制度问题"})
    assert response.status_code == 403
    generate.assert_not_awaited()


def test_invalid_citation_cannot_be_returned_as_supported(qa_client):
    client, retrieve, generate = qa_client
    retrieve.return_value = [chunk()]
    generate.return_value = SimpleNamespace(content="不存在的第二十条允许跳过申请。[99]")
    response = client.post("/api/v1/qa", json={"question": "能跳过申请吗？"})
    assert response.status_code == 200
    data = response.json()["data"]
    assert "[99]" not in data["answer"]
    assert data["refused"] and not data["has_sufficient_evidence"]
    assert data["warnings"]


def test_valid_citation_is_locatable_and_client_cannot_downgrade(qa_client):
    client, retrieve, generate = qa_client
    retrieve.return_value = [chunk()]
    response = client.post(
        "/api/v1/qa", json={"question": "申请需要什么材料？", "data_level": "public"}
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert generate.await_args.kwargs["data_level"] == DataLevel.INTERNAL
    assert data["answer_kind"] == "grounded"
    assert data["has_sufficient_evidence"]
    assert data["citations"][0]["doc_id"] == "DOC-QA-1"
    assert data["citations"][0]["index"] == 1
    assert data["disclaimer"]


@pytest.mark.asyncio
async def test_scope_context_is_not_built_for_self_service_roles():
    user = User(
        id="self-user",
        username="self-user",
        name="普通党员",
        tenant_id="qa-tenant",
        role=UserRole.MEMBER,
        is_active=True,
    )
    context = await build_scope_context(SimpleNamespace(), user)
    assert context.has_content is False


def test_personal_identity_answer_uses_personal_context_without_retrieval(qa_client, monkeypatch):
    client, retrieve, generate = qa_client

    async def personal_context(*_args, **_kwargs):
        return PersonalContext(
            text="[本人档案]\n姓名：测试用户\n当前阶段：入党积极分子",
            sources=[
                {
                    "id": "profile-1",
                    "kind": "profile",
                    "title": "本人档案",
                }
            ],
            has_profile=True,
            data_level=DataLevel.INTERNAL,
        )

    monkeypatch.setattr("app.api.v1.qa.build_personal_context", personal_context)
    generate.return_value = SimpleNamespace(content="你是测试用户，当前为入党积极分子。")
    response = client.post(
        "/api/v1/qa",
        json={"question": "我是谁", "include_personal": True},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["answer_kind"] == "personal"
    assert data["citations"] == []
    assert data["personal_sources"][0]["title"] == "本人档案"
    retrieve.assert_not_awaited()


@pytest.mark.parametrize("level,expected", [("classified", 403), ("typo", 422)])
def test_invalid_or_classified_data_never_calls_models(qa_client, level, expected):
    client, retrieve, generate = qa_client
    response = client.post("/api/v1/qa", json={"question": "合成问题", "data_level": level})
    assert response.status_code == expected
    retrieve.assert_not_awaited()
    generate.assert_not_awaited()


def test_agent_mode_without_tool_choice_falls_back_to_normal_answer(qa_client):
    client, _retrieve, _generate = qa_client
    response = client.post(
        "/api/v1/qa",
        json={"question": "发展对象转预备党员需要哪些材料？", "agent": True},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["tool_trace"] == []
    assert data["answer"]


def test_agent_mode_returns_tool_trace_and_warning(qa_client, monkeypatch):
    from app.agent import AgentRun, ToolOutput, ToolTrace

    async def fake_run_agent(**_kwargs):
        return AgentRun(
            trace=ToolTrace(
                name="my_tasks",
                title="待办与提醒",
                status="executed",
                summary="待审材料 1 份",
                record_count=1,
            ),
            output=ToolOutput(
                summary="待审材料 1 份",
                text="[系统实时数据：本人待办]\n待审材料：1 份",
                record_count=1,
            ),
        )

    monkeypatch.setattr("app.api.v1.qa.run_agent", fake_run_agent)
    client, _retrieve, _generate = qa_client
    response = client.post(
        "/api/v1/qa",
        json={"question": "我还有哪些待办？", "agent": True},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["tool_trace"][0]["name"] == "my_tasks"
    assert data["tool_trace"][0]["status"] == "executed"
    assert any("系统实时数据" in warning for warning in data["warnings"])


def test_agent_response_includes_assistant_domain(qa_client, monkeypatch):
    from app.agent import AgentRun, ToolOutput, ToolTrace

    async def fake_run_agent(**_kwargs):
        return AgentRun(
            trace=ToolTrace(
                name="meeting_status",
                title="会议与归档情况",
                status="executed",
                summary="近 30 天会议 3 条",
                domain="meeting",
            ),
            output=ToolOutput(
                summary="近 30 天会议 3 条",
                text="[系统实时数据：会议情况]\n近 30 天会议 3 条",
                record_count=3,
            ),
        )

    monkeypatch.setattr("app.api.v1.qa.run_agent", fake_run_agent)
    client, _retrieve, _generate = qa_client
    response = client.post(
        "/api/v1/qa",
        json={"question": "最近会议情况怎么样？", "agent": True, "agent_domain": "meeting"},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["assistant"]["domain"] == "meeting"
    assert data["assistant"]["label"] == "三会一课"
    assert data["assistant"]["selected"] is True


def test_agent_mode_returns_pending_action(qa_client, monkeypatch):
    from datetime import datetime, timedelta

    from app.agent import AgentRun, ToolTrace
    from app.agent.schemas import PendingActionInfo

    async def fake_run_agent(**_kwargs):
        return AgentRun(
            trace=ToolTrace(
                name="create_meeting_draft",
                title="生成会议草稿",
                status="pending",
                action_id="action-1",
            ),
            pending=PendingActionInfo(
                id="action-1",
                tool="create_meeting_draft",
                title="生成会议草稿",
                summary="只生成草稿",
                status="pending",
                expires_at=datetime.utcnow() + timedelta(minutes=10),
                fields=[{"key": "title", "label": "会议标题", "value": "专题党课"}],
            ),
        )

    monkeypatch.setattr("app.api.v1.qa.run_agent", fake_run_agent)
    client, _retrieve, _generate = qa_client
    response = client.post(
        "/api/v1/qa",
        json={"question": "帮我起草下月专题党课", "agent": True},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["pending_actions"][0]["id"] == "action-1"
    assert data["pending_actions"][0]["status"] == "pending"
    assert data["pending_actions"][0]["fields"][0]["label"] == "会议标题"


def test_agent_clarification_returns_options_without_retrieval(qa_client, monkeypatch):
    from app.agent import AgentRun
    from app.agent.schemas import ClarificationInfo

    async def fake_run_agent(**_kwargs):
        return AgentRun(
            domain="organization",
            clarification=ClarificationInfo(
                question="请选择你想办理的方向，我会按所选模块继续。",
                original_question="帮我处理一下材料",
                options=[
                    {
                        "domain": "organization",
                        "label": "组织与党员",
                        "description": "查党员、组织进度、待办与材料",
                    }
                ],
            ),
        )

    monkeypatch.setattr("app.api.v1.qa.run_agent", fake_run_agent)
    client, retrieve, generate = qa_client
    response = client.post(
        "/api/v1/qa",
        json={"question": "帮我处理一下材料", "agent": True},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["clarification"]["options"][0]["domain"] == "organization"
    assert data["clarification"]["original_question"] == "帮我处理一下材料"
    assert data["assistant"]["label"] == "组织与党员"
    assert data["citations"] == []
    retrieve.assert_not_awaited()
    generate.assert_not_awaited()


def test_agent_domain_filters_knowledge_retrieval(qa_client):
    client, retrieve, _generate = qa_client
    retrieve.return_value = [chunk()]
    response = client.post(
        "/api/v1/qa",
        json={
            "question": "支部会议怎么开展？",
            "agent": True,
            "agent_domain": "meeting",
        },
    )
    assert response.status_code == 200
    assert retrieve.await_args.kwargs["filters"]["domain"] == "meeting"
