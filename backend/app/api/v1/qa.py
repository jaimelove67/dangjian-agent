"""知识问答接口"""

from __future__ import annotations

import logging
import re
from dataclasses import asdict
from datetime import date, datetime
from typing import Any, Literal, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import AgentContext, run_agent
from app.agent.actions import cancel_action, changed_fields, confirm_action, pending_info
from app.api.audit import audit_operation
from app.chains.session import SessionStore
from app.chains.workflow_interfaces import sensitive_check
from app.core.cache import CacheService, redis_manager
from app.core.config import settings, tenant_config
from app.core.constants import XLSX_MEDIA_TYPE
from app.core.domains import DOMAIN_LABELS, Domain
from app.core.metrics import observe_agent_clarification, observe_agent_tool
from app.core.security import Permission
from app.core.timeutil import as_utc_naive
from app.core.versions import version_fingerprint
from app.db.session import get_db
from app.deps import get_current_tenant, require_permissions
from app.llm.base import DataLevel
from app.models.qa_agent_action import QaAgentAction
from app.models.qa_session import QASession
from app.models.user import User, UserRole
from app.rag.privacy import LEVELS as DATA_LEVEL_ORDER
from app.rag.rag_service import RAGService
from app.rag.retrieval.access import knowledge_filters
from app.schemas.common import APIResponse, ErrorCode
from app.schemas.qa import DEFAULT_DISCLAIMER
from app.schemas.wf import SensitiveCheckRequest
from app.services.identity_service import IdentityService
from app.services.qa_attachment_service import (
    ATTACHMENT_TTL_SECONDS,
    MAX_ATTACHMENTS,
    QAAttachment,
    attachment_warnings,
    load_attachments,
    material_block,
    store_attachment,
)
from app.services.qa_personal_context import build_personal_context
from app.services.qa_record_io import build_qa_records
from app.services.qa_record_service import (
    MAX_EXPORT_ROWS,
    QaRecordFilters,
    QaRecordRow,
    count_qa_records,
    fetch_qa_records,
)
from app.services.qa_role_context import build_role_context
from app.services.qa_scope_context import build_scope_context
from app.services.qa_session_service import create_session, list_sessions, soft_delete_session

router = APIRouter()
logger = logging.getLogger(__name__)

#: 只问本人是谁、本人组织/阶段等身份事实时，直接依据本人资料回答，
#: 不进入制度检索和引用核验；否则“我是谁”会因没有制度角标被误拒。
_PERSONAL_IDENTITY_QUERY = re.compile(
    r"(我是谁|我叫什么|我的(姓名|名字|组织|支部|阶段|档案|基本信息|入党时间|转正时间|党龄)"
    r"|我是什么阶段|我在哪个支部|我属于哪个支部)"
)
_PERSONAL_QUERY_HINT = re.compile(
    r"((我的|本人)(档案|材料|阶段|支部|组织|流程|进度|发展|入党|转正|思想汇报|"
    r"培养|政审|公示|介绍人|联系人|缺什么|还缺|下一步|到哪一步))"
)

# 问答需要基本的查询权限
_require_query = require_permissions(Permission.QA_ASK)
# 问答记录集中查看属治理与审计能力（T-SYS-06）：与"本人档案口径"分开授权
_require_audit = require_permissions(Permission.AUDIT_QUERY)


class QuestionRequest(BaseModel):
    """问答请求"""

    question: str = Field("", description="用户问题", max_length=500)
    data_level: Optional[DataLevel] = Field(
        None,
        description="内容分级提示；服务端会提高至登录态及实际依据所需级别，涉密内容拒绝处理",
    )
    use_reranker: bool = Field(True, description="是否使用重排模型")
    top_k: Optional[int] = Field(None, description="检索结果数量，省略时使用租户配置", ge=1, le=50)
    session_id: Optional[str] = Field(
        None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"
    )
    include_expired: Optional[bool] = Field(
        None, description="是否检索历史文件，省略时使用租户配置（回答会提示失效风险）"
    )
    attachment_ids: list[str] = Field(
        default_factory=list,
        max_length=MAX_ATTACHMENTS,
        description=(
            "已上传附件的编号（由 POST /qa/attachments 返回，2 小时内有效）；"
            "附件只作为提问背景材料进提示词，不参与检索、不占引用编号"
        ),
    )
    include_personal: bool = Field(
        False,
        description=(
            "是否参考当前账号本人的档案、基本信息采集表和个人提交材料；"
            "个人资料只作本人情况参考，不作为制度依据"
        ),
    )
    agent: bool = Field(
        False,
        description=(
            "是否允许智能体在回答前读取系统实时数据（只读工具，按当前账号权限与组织范围过滤）"
        ),
    )
    agent_domain: Optional[
        Literal["policy", "organization", "meeting", "learning", "notification", "platform"]
    ] = Field(
        None,
        description="用户选择的业务领域；用于低置信度追问后的定向办理",
    )

    @model_validator(mode="after")
    def _require_question_or_attachment(self) -> "QuestionRequest":
        """只带附件、不写问题也算一次有效提问：要看的材料本身已经说明来意"""
        if not self.question.strip() and not self.attachment_ids:
            raise ValueError("请输入问题，或上传至少一份附件后再提问")
        return self


class QAAttachmentSchema(BaseModel):
    """问答附件（只回元数据，不回正文）"""

    id: str = Field(..., description="附件编号，提问时回传")
    file_name: str
    size: int = Field(..., description="原始文件字节数")
    chars: int = Field(..., description="实际参与作答的正文字数")
    truncated: bool = Field(False, description="正文是否因过长被截断")
    ocr: bool = Field(False, description="正文是否由云端文字识别（OCR）得到")
    notes: list[str] = Field(
        default_factory=list, description="附件提示（OCR 误差、只识别了部分页等），随回答一起展示"
    )


class PersonalSourceSchema(BaseModel):
    """本次回答参考的本人资料来源（只回元数据，不回正文）"""

    id: str
    kind: str
    title: str
    material_type: str = ""
    occurred_on: str = ""
    version: int = 0


class CitationSchema(BaseModel):
    """引用"""

    title: str
    issuer: str
    doc_number: Optional[str] = None
    article: Optional[str] = None
    content: str
    score: float
    index: int
    doc_id: str
    file_name: Optional[str] = None
    effective_date: Optional[date] = None
    expiration_date: Optional[date] = None
    visibility: Optional[str] = None
    security_level: Optional[str] = None
    level: Optional[str] = None
    chunk_id: Optional[str] = None
    content_revision: Optional[int] = None


class AccessContextSchema(BaseModel):
    """本次回答使用的角色与权限范围（只回标签，不回个人资料正文）"""

    role: str
    role_label: str
    business_scope: str
    business_scope_label: str
    knowledge_scopes: list[str] = Field(default_factory=list)
    knowledge_scope_labels: list[str] = Field(default_factory=list)
    version: str = "v1"


AnswerKind = Literal["grounded", "grounded_personal", "personal", "advisory", "refused"]


class ToolTraceSchema(BaseModel):
    """本次回答调用的系统数据工具（只回名称与结果摘要）"""

    name: str
    title: str
    status: Literal["executed", "rejected", "failed", "pending"]
    summary: str = ""
    duration_ms: int = 0
    record_count: int = 0
    action_id: str = ""
    domain: str = ""


class PendingActionSchema(BaseModel):
    """待确认操作；确认后才真正写入业务草稿。"""

    id: str
    tool: str
    title: str
    summary: str
    status: Literal["pending", "executed", "failed", "rejected", "expired"]
    expires_at: datetime
    fields: list[dict[str, str]] = Field(default_factory=list)
    editable: list[str] = Field(default_factory=list, description="确认前允许修改的字段")
    result: Optional[dict[str, Any]] = None


class ClarificationOptionSchema(BaseModel):
    domain: str
    label: str
    description: str


class ClarificationSchema(BaseModel):
    question: str
    original_question: str
    options: list[ClarificationOptionSchema] = Field(default_factory=list)


class AssistantSchema(BaseModel):
    """本次回答使用的领域助手；只回标签，不回内部提示词。"""

    domain: str
    label: str
    selected: bool = False


class ConfirmActionRequest(BaseModel):
    """确认时提交的最终字段；只允许覆盖工具声明的可编辑字段。"""

    args: dict[str, Any] = Field(default_factory=dict)


class QuestionResponse(BaseModel):
    """问答响应"""

    answer: str = Field(..., description="生成的答案")
    answer_kind: Literal["grounded", "grounded_personal", "personal", "advisory", "refused"] = (
        Field(
            "advisory",
            description=("回答类型：制度依据 / 制度依据+本人情况 / 仅本人资料 / 办理参考 / 拒答"),
        )
    )
    citations: list[CitationSchema] = Field(..., description="引用列表")
    retrieved_count: int = Field(..., description="检索到的片段数量")
    used_count: int = Field(..., description="用于生成答案的片段数量")
    has_sufficient_evidence: bool = Field(..., description="是否有足够的依据")
    warnings: list[str] = Field(default_factory=list)
    disclaimer: str
    refused: bool
    #: 无依据时的结构化原因；只用于界面说明，不把“没检索到”误写成“文件未上传”。
    no_answer_reason: Optional[str] = None
    no_answer_note: Optional[str] = None
    session_id: Optional[str] = None
    #: 本次回答使用的角色、业务范围和知识库范围；历史记录中保留当时的快照。
    access_context: Optional[AccessContextSchema] = Field(
        default=None, description="本次回答的角色与权限范围"
    )
    #: 本次提问携带的附件（只回元数据）。材料不进引用，只说明"看过哪些材料"。
    attachments: list[QAAttachmentSchema] = Field(default_factory=list)
    #: 本次回答读取的系统实时数据（只读工具），只回名称与结果摘要。
    tool_trace: list[ToolTraceSchema] = Field(default_factory=list)
    #: 本次回答生成的待确认操作；确认后才写入业务草稿。
    pending_actions: list[PendingActionSchema] = Field(default_factory=list)
    #: 领域路由置信度低时的方向选项；有该字段时不检索制度库。
    clarification: Optional[ClarificationSchema] = None
    #: 本次回答使用的领域助手；平台管理员、关闭智能体或演示模式为空。
    assistant: Optional[AssistantSchema] = None
    #: 本次回答参考的本人资料（档案、采集表、个人材料），只回元数据。
    personal_sources: list[PersonalSourceSchema] = Field(default_factory=list)
    # 版本指纹（SEC-11 / T-SEC-11）：这条答案由哪个提示词版本、哪个工作流契约版本产出。
    # 写入问答记录后即可事后追溯；引用条各自带 content_revision 说明引的是哪一版。
    versions: dict[str, Any] = Field(
        default_factory=dict, description="本次回答的版本指纹（提示词与工作流契约版本）"
    )


class QASessionItem(QuestionResponse):
    id: str
    question: str
    data_level: DataLevel
    created_at: datetime

    @classmethod
    def from_record(cls, record: QASession) -> "QASessionItem":
        # 003/004 已保存的引用可能没有本地新增的编号和文档标识。
        citations = []
        for index, citation in enumerate(record.citations or [], 1):
            values = {"index": index, "doc_id": "", "score": 0, "content": "", **citation}
            citations.append(CitationSchema(**values))
        warnings = list(record.warnings or [])
        if any(not citation.doc_id for citation in citations):
            warnings.append("部分历史引用未包含文件标识，请核对原文。")
        attachments = [
            QAAttachmentSchema(**item)
            for item in (getattr(record, "attachments", None) or [])
            if isinstance(item, dict) and item.get("id")
        ]
        personal_sources = [
            PersonalSourceSchema(**item)
            for item in (getattr(record, "personal_sources", None) or [])
            if isinstance(item, dict) and item.get("id")
        ]
        access_context = None
        raw_access = getattr(record, "access_context", None)
        if isinstance(raw_access, dict):
            try:
                access_context = AccessContextSchema(**raw_access)
            except (TypeError, ValidationError):
                # 旧记录或人工导入的异常数据不应阻断历史列表。
                access_context = None
        answer_kind: AnswerKind = (
            "refused"
            if record.refused
            else (
                "grounded_personal"
                if citations and personal_sources
                else "grounded" if citations else "personal" if personal_sources else "advisory"
            )
        )
        assistant = None
        raw_assistant = getattr(record, "assistant_domain", None)
        if raw_assistant:
            try:
                key = Domain(raw_assistant)
                assistant = AssistantSchema(
                    domain=key.value,
                    label=DOMAIN_LABELS[key],
                    selected=False,
                )
            except (ValueError, KeyError):
                assistant = None
        return cls(
            id=str(record.id),
            question=record.question,
            data_level=DataLevel(record.data_level),
            created_at=record.created_at,
            answer=record.answer,
            answer_kind=answer_kind,
            citations=citations,
            retrieved_count=record.retrieved_count,
            used_count=record.used_count,
            has_sufficient_evidence=record.has_sufficient_evidence,
            warnings=warnings,
            disclaimer=record.disclaimer,
            refused=record.refused,
            session_id=record.session_id,
            access_context=access_context,
            attachments=attachments,
            personal_sources=personal_sources,
            assistant=assistant,
            # 本功能上线前的历史记录没有版本指纹，返回空字典，界面显示"未留痕"
            versions=dict(record.versions or {}),
        )


class QASessionListResponse(BaseModel):
    items: list[QASessionItem]
    total: int
    page: int
    page_size: int


class QARecordItem(BaseModel):
    """治理与审计视图的一行问答记录（含提问人标识与依据情况）"""

    id: str
    user_id: str
    asker: str
    username: str
    question: str
    answer: str
    data_level: str
    refused: bool
    has_sufficient_evidence: bool
    retrieved_count: int
    used_count: int
    citation_count: int
    warning_count: int
    is_deleted: bool
    created_at: datetime
    session_id: Optional[str] = None
    #: 版本指纹（SEC-11）：提示词 / 工作流契约版本；上线前的记录为空字典
    versions: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_record(cls, row: QaRecordRow) -> "QARecordItem":
        """显式逐字段映射：新增行字段时不会静默漏出对外契约。"""
        return cls(
            id=row.id,
            user_id=row.user_id,
            asker=row.asker,
            username=row.username,
            question=row.question,
            answer=row.answer,
            data_level=row.data_level,
            refused=row.refused,
            has_sufficient_evidence=row.has_sufficient_evidence,
            retrieved_count=row.retrieved_count,
            used_count=row.used_count,
            citation_count=row.citation_count,
            warning_count=row.warning_count,
            is_deleted=row.is_deleted,
            created_at=row.created_at,
            session_id=row.session_id,
            versions=dict(row.versions or {}),
        )


class QARecordListResponse(BaseModel):
    items: list[QARecordItem]
    total: int
    page: int
    page_size: int
    #: 当前筛选口径（导出与列表共用一个说法，避免"导出了什么"说不清）
    scope_note: str


def _trace_id(request: Request) -> Optional[str]:
    return getattr(request.state, "trace_id", None)


def _assistant_for(
    user: User, body: QuestionRequest, agent_run: Any, agent_enabled: bool
) -> Optional[AssistantSchema]:
    """生成领域助手标签；平台管理员、关闭开关或没有领域时为空。"""
    if not body.agent or not agent_enabled or user.role == UserRole.SYSTEM_ADMIN:
        return None
    domain = ""
    if agent_run is not None:
        trace = getattr(agent_run, "trace", None)
        domain = trace.domain if trace is not None else getattr(agent_run, "domain", "")
    if not domain:
        return None
    try:
        key = Domain(domain)
    except ValueError:
        return None
    return AssistantSchema(
        domain=key.value,
        label=DOMAIN_LABELS[key],
        selected=bool(body.agent_domain),
    )


def _session_store(user: User) -> SessionStore:
    return SessionStore(
        CacheService(redis_manager.client),
        owner_id=str(user.id),
        ttl_seconds=settings.SESSION_TTL_SECONDS,
        max_turns=settings.SESSION_MAX_TURNS,
    )


async def _qa_record_filters(
    user_id: Optional[str] = Query(None, max_length=36, description="按提问人编号筛选"),
    keyword: Optional[str] = Query(None, max_length=100, description="按问题或回答内容模糊匹配"),
    data_level: Optional[DataLevel] = Query(None, description="按数据级别筛选"),
    refused: Optional[bool] = Query(None, description="true 仅看无依据拒答"),
    has_evidence: Optional[bool] = Query(None, description="false 仅看无足够依据"),
    start_at: Optional[datetime] = Query(None, description="起始时间（含）"),
    end_at: Optional[datetime] = Query(None, description="结束时间（含）"),
    include_deleted: bool = Query(False, description="是否包含提问人已软删除的记录"),
    tenant_id: Optional[str] = Query(
        None, max_length=36, description="查看其他租户仅平台管理员可用"
    ),
    user: User = Depends(_require_audit),
    db: AsyncSession = Depends(get_db),
) -> QaRecordFilters:
    """集中查看的筛选条件：时间范围校验 + 租户边界收口在一处，两个接口共用"""
    start = as_utc_naive(start_at)
    end = as_utc_naive(end_at)
    if start and end and start > end:
        raise HTTPException(422, "开始时间不能晚于结束时间")
    # 跨租户查看仅平台管理员；其余账号一律锁在自己的租户内（复用身份管理口径）
    target = await IdentityService(db, user).tenant(tenant_id)
    return QaRecordFilters(
        tenant_id=str(target.id),
        user_id=user_id,
        keyword=keyword.strip() if keyword and keyword.strip() else None,
        data_level=data_level.value if data_level else None,
        refused=refused,
        has_evidence=has_evidence,
        start_at=start,
        end_at=end,
        include_deleted=include_deleted,
    )


@router.post(
    "/qa/attachments",
    response_model=APIResponse[QAAttachmentSchema],
    summary="上传问答附件（临时材料）",
    description=(
        "上传本次提问要一并参考的材料，服务端立即抽取正文并暂存在会话缓存中"
        f"（{ATTACHMENT_TTL_SECONDS // 3600} 小时有效），返回的编号在提问时回传即可。"
        "支持 .txt / .md / .pdf / .docx；开启 OCR 后还支持图片与扫描件，"
        "但需显式传 cloud_ocr=true 表示用户确认这批图片可发送到云端识别。"
        "材料只作为提问背景，不作为制度依据，不参与检索，也不占用引用编号。"
    ),
    tags=["知识问答"],
)
async def upload_qa_attachment(
    request: Request,
    file: UploadFile = File(..., description="待解析的附件：.txt / .md / .pdf / .docx / 图片"),
    cloud_ocr: bool = Form(
        False, description="是否允许把图片/扫描件发送到云端识别文字（需用户明确同意）"
    ),
    user: User = Depends(_require_query),
    tenant_id: str = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[QAAttachmentSchema]:
    """暂存一份问答附件（解析失败要说清原因与出路，见 service 层的分因提示）"""
    # 多读 1 字节即可判断越界，不必把超大文件整个读进内存
    content = await file.read(settings.MAX_UPLOAD_SIZE + 1)
    attachment: QAAttachment = await store_attachment(
        CacheService(redis_manager.client),
        tenant_id=tenant_id,
        user_id=str(user.id),
        file_name=file.filename or "未命名附件",
        data=content,
        cloud_ocr=cloud_ocr,
        context={
            "tenant_id": tenant_id,
            "user_id": str(user.id),
            "request_id": _trace_id(request),
        },
    )
    await audit_operation(
        db,
        request,
        user,
        action="qa_attachment_upload",
        resource_type="qa_attachment",
        data_level="internal",
        new_value={
            "file_name": attachment.file_name,
            "size": attachment.size,
            "chars": attachment.chars,
            "truncated": attachment.truncated,
            # 出网确认留痕：谁在什么时候同意把哪份材料发到云端识别
            "ocr": attachment.ocr,
            "attachment_id": attachment.id,
        },
    )
    await db.commit()
    return APIResponse(data=QAAttachmentSchema(**attachment.summary()), trace_id=_trace_id(request))


@router.post(
    "/qa",
    response_model=APIResponse[QuestionResponse],
    summary="知识问答",
    description="基于知识库的RAG问答",
    tags=["知识问答"],
)
async def ask_question(
    body: QuestionRequest,
    request: Request,
    user: User = Depends(_require_query),
    tenant_id: str = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[QuestionResponse]:
    """知识问答"""

    # 账号角色仅决定资料访问上限，不能把管理员的普通问题都判为敏感。
    # WF-04 标准入口（T-WF02-13）：给出判定级别、命中原因与可执行出路，这里只负责拒绝方式。
    decision = sensitive_check(
        SensitiveCheckRequest(
            text=body.question,
            declared_level=body.data_level.value if body.data_level else None,
        )
    )
    logger.info(
        "qa_sensitive_decision",
        extra={
            "tenant_id": tenant_id,
            "workflow": decision.workflow,
            "workflow_version": decision.version,
            "level": decision.level,
            "cloud_allowed": decision.cloud_allowed,
            "reasons": decision.reasons,
        },
    )
    if not decision.cloud_allowed:
        # 出处写进 detail：只报“无法处理”等于让用户无从下手（可执行出路见 WF-04 契约）
        raise HTTPException(status_code=403, detail=decision.guidance)
    data_level = DataLevel(decision.level)

    top_k = body.top_k or tenant_config.get(tenant_id, "retrieval_top_k")
    context_top_k = min(tenant_config.get(tenant_id, "rerank_top_k"), top_k)
    include_expired = (
        body.include_expired
        if body.include_expired is not None
        else not tenant_config.get(tenant_id, "exclude_expired_by_default")
    )
    # 附件：只按当前用户自己的编号取回（过期就明确要求重传），正文进提示词材料块。
    # 没有附件时不要触碰 Redis，保证未启用缓存的部署和纯问答测试也能工作。
    attachments = (
        await load_attachments(
            CacheService(redis_manager.client),
            tenant_id=tenant_id,
            user_id=str(user.id),
            attachment_ids=body.attachment_ids,
        )
        if body.attachment_ids
        else []
    )
    personal = await build_personal_context(db, user) if body.include_personal else None
    scope = await build_scope_context(db, user) if body.include_personal else None
    personal_used = bool(personal and personal.has_content)
    scope_used = bool(scope and scope.has_content)
    context_used = personal_used or scope_used
    personal_only = bool(personal_used and _PERSONAL_IDENTITY_QUERY.search(body.question.strip()))
    if personal_used and personal is not None:
        data_level = max([data_level, personal.data_level], key=DATA_LEVEL_ORDER.index)
    if scope_used and scope is not None:
        data_level = max([data_level, scope.data_level], key=DATA_LEVEL_ORDER.index)
    material_parts: list[str] = []
    attachment_text = material_block(attachments)
    if attachment_text:
        material_parts.append(attachment_text)
    if personal_used and personal is not None:
        material_parts.append(personal.text)
    if scope_used and scope is not None:
        material_parts.append(scope.text)
    # 只读工具：由模型选择是否需要系统实时数据；学校可在业务参数中关闭。
    school_rules = tenant_config.get(tenant_id, "school_business", {}) or {}
    agent_enabled = school_rules.get("agent_tools_enabled", True) is not False
    agent_run = None
    assistant = None
    if body.agent and agent_enabled:
        agent_run = await run_agent(
            question=body.question,
            ctx=AgentContext(
                db=db,
                user=user,
                tenant_id=tenant_id,
                request_id=_trace_id(request) or "",
                session_id=body.session_id,
            ),
            data_level=data_level,
            domain=body.agent_domain,
        )
        if agent_run.trace is not None:
            observe_agent_tool(
                agent_run.trace.domain,
                agent_run.trace.name,
                agent_run.trace.status,
                agent_run.trace.duration_ms / 1000,
            )
        assistant = _assistant_for(user, body, agent_run, agent_enabled)
        if agent_run.clarification is not None:
            role_context = build_role_context(user)
            clarification = ClarificationSchema(**asdict(agent_run.clarification))
            observe_agent_clarification(
                clarification.options[0].domain if clarification.options else "policy"
            )
            response = QuestionResponse(
                answer=clarification.question,
                answer_kind="advisory",
                citations=[],
                retrieved_count=0,
                used_count=0,
                has_sufficient_evidence=False,
                warnings=["本次未检索制度库；请选择方向后重新提问。"],
                disclaimer=DEFAULT_DISCLAIMER,
                refused=False,
                session_id=body.session_id,
                access_context=AccessContextSchema(**role_context.as_dict()),
                clarification=clarification,
                assistant=assistant,
                versions=version_fingerprint(tenant_id),
            )
            try:
                history_response = response.model_dump(mode="json")
                history_response.pop("answer_kind", None)
                history_response.pop("no_answer_reason", None)
                history_response.pop("no_answer_note", None)
                history_response.pop("clarification", None)
                history_response.pop("tool_trace", None)
                history_response.pop("pending_actions", None)
                history_response["agent_action_ids"] = []
                history_response["assistant_domain"] = assistant.domain if assistant else None
                history_response.pop("assistant", None)
                async with db.begin_nested():
                    await create_session(
                        db,
                        tenant_id=str(user.tenant_id),
                        user_id=str(user.id),
                        question=body.question,
                        data_level=data_level.value,
                        response=history_response,
                    )
            except SQLAlchemyError as exc:
                logger.warning(
                    "qa_history_write_failed",
                    extra={
                        "request_id": _trace_id(request),
                        "error_type": type(exc).__name__,
                    },
                )
                response.warnings.append("问答历史保存失败，本次回答仍可使用。")
            await audit_operation(
                db,
                request,
                user,
                action="qa_clarify",
                resource_type="qa",
                data_level=data_level.value,
                new_value={
                    "domains": [item.domain for item in clarification.options],
                    "original_question_length": len(body.question),
                },
            )
            await db.commit()
            return APIResponse(
                data=response,
                trace_id=_trace_id(request),
            )
        if agent_run.output and agent_run.output.text:
            material_parts.append(agent_run.output.text)
    # 角色上下文只约束办理建议的职责边界，不受“参考我的资料”开关影响，
    # 也不写入 material_parts：它不是用户材料，更不能被当成制度依据。
    role_context = build_role_context(user)
    # 创建 RAG 服务
    rag_service = RAGService(
        db,
        data_level=data_level,
        retrieval_top_k=top_k,
        context_top_k=context_top_k,
        use_reranker=body.use_reranker,
        session=_session_store(user) if body.session_id else None,
        context={"tenant_id": tenant_id, "user_id": str(user.id), "request_id": _trace_id(request)},
        no_evidence_threshold=tenant_config.get(tenant_id, "no_evidence_threshold"),
        material="\n\n".join(material_parts) or None,
        material_only=personal_only,
        role_context=role_context.text,
    )

    # 执行问答
    filters = knowledge_filters(user, include_expired=include_expired)
    if body.agent_domain and body.agent_domain != "policy":
        filters["domain"] = body.agent_domain
    rag_response = await rag_service.ask(body.question, filters=filters, session_id=body.session_id)

    # 转换响应
    citations = [CitationSchema(**asdict(c)) for c in rag_response.citations]
    warnings = list(rag_response.warnings) + attachment_warnings(attachments)
    if agent_run and agent_run.output and agent_run.output.text:
        warnings.append(
            "本次回答使用了系统实时数据；数据来自业务台账，仅说明当前状态，不作为制度依据。"
        )
        warnings.extend(agent_run.output.warnings)
    tool_traces = (
        [ToolTraceSchema(**asdict(agent_run.trace))] if agent_run and agent_run.trace else []
    )
    pending_actions = (
        [PendingActionSchema(**asdict(agent_run.pending))]
        if agent_run and agent_run.pending
        else []
    )
    if not body.include_personal and _PERSONAL_QUERY_HINT.search(body.question):
        warnings.append("这个问题涉及本人情况；如需结合本人档案或材料回答，请开启“参考我的资料”。")
    if attachments:
        warnings.append(
            f"本次回答同时参考了你上传的 {len(attachments)} 份材料；材料内容不作为制度依据。"
        )
    if personal_used and personal is not None:
        warnings.extend(personal.warnings)
        warnings.append(
            "本次回答参考了你的本人档案、基本信息采集表、材料清单或发展流程；"
            "个人资料仅作本人情况参考，不作为制度依据。"
        )
    if scope_used and scope is not None:
        warnings.extend(scope.warnings)
    if body.include_personal and not context_used:
        warnings.append("当前账号没有可参考的本人档案或授权范围统计，本次仅依据制度库回答。")
    personal_sources = [
        PersonalSourceSchema(**item)
        for source_group in (
            personal.sources if personal_used and personal is not None else [],
            scope.sources if scope_used and scope is not None else [],
        )
        for item in source_group
    ]
    answer_kind: AnswerKind = (
        "refused"
        if rag_response.refused
        else (
            "grounded_personal"
            if citations and context_used
            else "grounded" if citations else "personal" if context_used else "advisory"
        )
    )
    response = QuestionResponse(
        answer=rag_response.answer,
        answer_kind=answer_kind,
        citations=citations,
        retrieved_count=rag_response.retrieved_count,
        used_count=rag_response.used_count,
        has_sufficient_evidence=rag_response.has_sufficient_evidence,
        warnings=list(dict.fromkeys(warnings)),
        disclaimer=rag_response.disclaimer,
        refused=rag_response.refused,
        no_answer_reason=rag_response.no_answer_reason,
        no_answer_note=rag_response.no_answer_note,
        session_id=body.session_id,
        access_context=AccessContextSchema(**role_context.as_dict()),
        attachments=[QAAttachmentSchema(**item.summary()) for item in attachments],
        personal_sources=personal_sources,
        tool_trace=tool_traces,
        pending_actions=pending_actions,
        assistant=assistant,
        # 版本留痕（SEC-11）：在"回答产生的那一刻"记下当时的提示词与工作流契约版本，
        # 而不是事后按当前配置倒推——配置随时可改，倒推会把旧答案说成新版本的产物。
        versions=version_fingerprint(tenant_id),
    )
    try:
        # 历史是可降级能力；SAVEPOINT 防止写历史失败破坏问答审计所在事务。
        # answer_kind 是响应期派生字段，不落库；历史回看时由引用/拒答状态重新推导。
        history_response = response.model_dump(mode="json")
        history_response.pop("answer_kind", None)
        # 原因说明是响应期派生字段，未落库；历史回看按引用/检索数量重新推导。
        history_response.pop("no_answer_reason", None)
        history_response.pop("no_answer_note", None)
        # 工具轨迹是响应期字段；只保存待确认操作编号，历史回看时读取当前状态。
        history_response["agent_action_ids"] = [item.id for item in pending_actions]
        history_response.pop("tool_trace", None)
        history_response.pop("pending_actions", None)
        history_response.pop("clarification", None)
        history_response["assistant_domain"] = assistant.domain if assistant else None
        history_response.pop("assistant", None)
        async with db.begin_nested():
            await create_session(
                db,
                tenant_id=str(user.tenant_id),
                user_id=str(user.id),
                question=body.question,
                data_level=data_level.value,
                response=history_response,
            )
    except SQLAlchemyError as exc:
        logger.warning(
            "qa_history_write_failed",
            extra={"request_id": _trace_id(request), "error_type": type(exc).__name__},
        )
        response.warnings.append("问答历史保存失败，本次回答仍可使用。")
    await audit_operation(
        db,
        request,
        user,
        action="qa_ask",
        resource_type="qa",
        data_level=data_level.value,
        new_value={
            "refused": rag_response.refused,
            "citations": [c.doc_id for c in rag_response.citations],
            "session_id": body.session_id,
            # 材料不进引用，但"这次问了什么、看了哪些材料"必须留痕
            "attachments": [{"file_name": a.file_name, "chars": a.chars} for a in attachments],
            "personal_sources": [
                {"kind": item.kind, "title": item.title} for item in personal_sources
            ],
            # 角色与范围是回答当时的权限快照；个人信息和材料正文不进入审计。
            "access_context": role_context.as_dict(),
            # 只读工具的名称、状态与摘要；不记录工具返回的名单和正文。
            "agent_tools": [item.model_dump() for item in tool_traces],
            "pending_actions": [item.id for item in pending_actions],
        },
    )
    await db.commit()

    return APIResponse(
        data=response,
        trace_id=_trace_id(request),
    )


def _pending_schema(action: QaAgentAction) -> PendingActionSchema:
    info = pending_info(action)
    return PendingActionSchema(
        id=info.id,
        tool=info.tool,
        title=info.title,
        summary=info.summary,
        status=info.status,  # type: ignore[arg-type]
        expires_at=info.expires_at,
        fields=info.fields,
        editable=info.editable,
        result=action.result if isinstance(action.result, dict) else None,
    )


@router.post(
    "/qa/actions/{action_id}/confirm",
    response_model=APIResponse[PendingActionSchema],
    summary="确认并执行智能体草稿操作",
    tags=["知识问答"],
)
async def confirm_qa_action(
    action_id: str,
    request: Request,
    body: Optional[ConfirmActionRequest] = None,
    user: User = Depends(_require_query),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[PendingActionSchema]:
    """确认后执行写操作；重复确认、过期或越权一律拒绝。"""
    try:
        action, _output = await confirm_action(
            db,
            user,
            action_id,
            request_id=_trace_id(request) or "",
            overrides=body.args if body else None,
        )
    except HTTPException:
        # 过期、失败等状态需要落库，否则下一次读取仍显示 pending。
        await db.commit()
        raise
    await audit_operation(
        db,
        request,
        user,
        action="qa_agent_confirm",
        resource_type="qa_agent_action",
        resource_id=str(action.id),
        data_level="internal",
        new_value={
            "tool": action.tool_name,
            "status": action.status,
            "edited": action.edited_at is not None,
            # 只记录字段名，不把通知正文或会议议程写进审计。
            "changed_fields": changed_fields(action),
            "result": action.result,
        },
    )
    await db.commit()
    return APIResponse(data=_pending_schema(action), trace_id=_trace_id(request))


@router.post(
    "/qa/actions/{action_id}/cancel",
    response_model=APIResponse[PendingActionSchema],
    summary="取消智能体待确认操作",
    tags=["知识问答"],
)
async def cancel_qa_action(
    action_id: str,
    request: Request,
    user: User = Depends(_require_query),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[PendingActionSchema]:
    """取消尚未执行的待确认操作；已执行的操作不能取消。"""
    action = await cancel_action(db, user, action_id)
    await audit_operation(
        db,
        request,
        user,
        action="qa_agent_cancel",
        resource_type="qa_agent_action",
        resource_id=str(action.id),
        data_level="internal",
        new_value={"tool": action.tool_name, "status": action.status},
    )
    await db.commit()
    return APIResponse(data=_pending_schema(action), trace_id=_trace_id(request))


async def _actions_for_sessions(
    db: AsyncSession, user: User, records: list[QASession]
) -> dict[str, QaAgentAction]:
    """按历史记录里的编号批量读取当前待确认操作状态。"""
    ids = {
        str(action_id)
        for record in records
        for action_id in (getattr(record, "agent_action_ids", None) or [])
    }
    if not ids:
        return {}
    rows = (
        (
            await db.execute(
                select(QaAgentAction).where(
                    QaAgentAction.id.in_(ids),
                    QaAgentAction.tenant_id == str(user.tenant_id),
                    QaAgentAction.user_id == str(user.id),
                    QaAgentAction.is_deleted.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    return {str(row.id): row for row in rows}


@router.get(
    "/qa/sessions",
    response_model=APIResponse[QASessionListResponse],
    summary="当前用户的长期问答记录",
    tags=["知识问答"],
)
async def list_qa_sessions(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(_require_query),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[QASessionListResponse]:
    records, total = await list_sessions(
        db,
        tenant_id=str(user.tenant_id),
        user_id=str(user.id),
        page=page,
        page_size=page_size,
    )
    actions = await _actions_for_sessions(db, user, records)
    items = []
    for record in records:
        item = QASessionItem.from_record(record)
        item.pending_actions = [
            _pending_schema(actions[action_id])
            for action_id in (record.agent_action_ids or [])
            if action_id in actions
        ]
        items.append(item)
    return APIResponse(
        data=QASessionListResponse(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
        ),
        trace_id=_trace_id(request),
    )


@router.get("/qa/history", response_model=APIResponse[list[dict]], summary="当前用户的会话历史")
async def read_history(
    request: Request,
    session_id: str = Query(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
    user: User = Depends(_require_query),
) -> APIResponse[list[dict]]:
    history = await _session_store(user).get_history(str(user.tenant_id), session_id)
    return APIResponse(data=[asdict(turn) for turn in history], trace_id=_trace_id(request))


@router.get(
    "/qa/records",
    response_model=APIResponse[QARecordListResponse],
    summary="问答记录集中查看（治理与审计）",
    description=(
        "按提问人、关键词、数据级别、结果、依据与时间范围查看本租户问答记录；"
        "默认不含提问人已软删除的记录，跨租户查看仅平台管理员可用。"
    ),
    tags=["知识问答"],
)
async def list_qa_records(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(40, ge=1, le=100),
    filters: QaRecordFilters = Depends(_qa_record_filters),
    user: User = Depends(_require_audit),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[QARecordListResponse]:
    """学校治理视图：本人档案口径之外的集中查看（T-SYS-06）。"""
    total = await count_qa_records(db, filters)
    rows = await fetch_qa_records(db, filters, offset=(page - 1) * page_size, limit=page_size)
    return APIResponse(
        data=QARecordListResponse(
            items=[QARecordItem.from_record(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
            scope_note=filters.scope_note(),
        ),
        trace_id=_trace_id(request),
    )


@router.get(
    "/qa/records/export",
    response_model=None,
    summary="导出问答记录（Excel）",
    description=(
        "按当前筛选导出问答记录台账，附导出说明（筛选口径 / 条数 / 导出人）；"
        "导出动作写入审计，超出行数上限时提示分批导出。"
    ),
    tags=["知识问答"],
)
async def export_qa_records(
    request: Request,
    filters: QaRecordFilters = Depends(_qa_record_filters),
    user: User = Depends(_require_audit),
    db: AsyncSession = Depends(get_db),
) -> Response:
    total = await count_qa_records(db, filters)
    if total > MAX_EXPORT_ROWS:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={
                "code": ErrorCode.BUSINESS_ERROR,
                "message": (
                    f"当前条件共 {total} 条，超过单次导出上限 {MAX_EXPORT_ROWS} 条："
                    "请缩小时间范围或按提问人分批导出，避免生成打不开的大文件。"
                ),
            },
        )
    rows = await fetch_qa_records(db, filters, offset=0, limit=MAX_EXPORT_ROWS)
    content = build_qa_records(
        rows,
        scope_note=filters.scope_note(),
        exported_by=f"{user.name}（{user.username}）",
    )
    await audit_operation(
        db,
        request,
        user,
        action="export",
        resource_type="qa_record",
        data_level="internal",
        new_value={"rows": len(rows), "scope": filters.scope_note()},
    )
    await db.commit()
    return Response(
        content=content,
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": 'attachment; filename="qa-records.xlsx"',
            "Cache-Control": "no-store",
        },
    )


@router.delete(
    "/qa/sessions/{session_record_id}",
    response_model=APIResponse[dict],
    summary="删除本人一条长期问答记录",
    tags=["知识问答"],
)
async def delete_qa_session(
    session_record_id: str,
    request: Request,
    user: User = Depends(_require_query),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[dict]:
    """软删除本人记录：他人记录、跨租户与不存在的记录都返回同一结果。"""
    removed = await soft_delete_session(
        db,
        tenant_id=str(user.tenant_id),
        user_id=str(user.id),
        session_record_id=session_record_id,
    )
    if not removed:
        await db.rollback()
        raise HTTPException(404, "问答记录不存在或无权删除")
    await audit_operation(
        db,
        request,
        user,
        action="delete",
        resource_type="qa_session",
        resource_id=session_record_id,
        data_level="internal",
        new_value={"is_deleted": True},
    )
    await db.commit()
    return APIResponse(data={"id": session_record_id, "deleted": True}, trace_id=_trace_id(request))
