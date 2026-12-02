"""知识查询的强制授权、公共库和时效过滤。

公共库查询需要越过普通 ORM 的租户等值过滤，因此仅在追加本模块策略的
语句执行期间绕过它；其他业务查询仍由原租户监听器保护。
"""

from datetime import date
from typing import Any

from sqlalchemy import Result, Select, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_role_profile
from app.core.tenant import TenantIsolationError, bypass_tenant_filter, get_tenant_id
from app.models.knowledge import EmbeddingChunk, KnowledgeDoc
from app.models.tenant import Tenant
from app.models.user import User

DATA_LEVELS = ("public", "internal", "sensitive", "classified")


def knowledge_filters(
    user: User, *, include_expired: bool = False, include_unpublished: bool = False
) -> dict[str, Any]:
    """只从登录用户生成授权条件，不接受客户端权限列表。

    ``include_unpublished`` 仅供知识库管理/审核界面查看待审内容，检索与问答链路
    不会传入，保证未审核内容不进入答案依据（T-KB-12）。
    """
    profile = get_role_profile(user.role)
    return {
        "tenant_id": str(user.tenant_id),
        "knowledge_scopes": list(profile.knowledge_scopes),
        "max_security_level": profile.data_level.value,
        "org_unit_id": user.org_unit_id,
        "org_unit_ids": getattr(
            user, "knowledge_org_ids", [user.org_unit_id] if user.org_unit_id else []
        ),
        "all_org_units": profile.business_scope == "all",
        "include_expired": include_expired,
        "include_unpublished": include_unpublished,
    }


def public_library_owner_ids():
    """公共库归属租户：只承认平台租户维护的条目。

    公共库是「平台统一维护、各校共用」的中央与省级资料。学校租户下即使把文档
    标成 central + public，也只能在本校可见——否则某校抓取、上传或演示用的资料
    会顺着公共库分支外溢到全平台，别的学校会把它当成本校问答依据。
    """
    return select(Tenant.id).where(
        Tenant.tenant_type == "platform",
        Tenant.is_deleted.is_(False),
    )


def apply_knowledge_access(stmt: Select, filters: dict[str, Any], *, chunks: bool = True) -> Select:
    """强制限制租户、公开共享、角色、组织和有效日期。"""
    tenant_id = filters.get("tenant_id") or get_tenant_id()
    if not tenant_id:
        raise TenantIsolationError("知识查询缺少租户上下文")
    scopes = filters.get("knowledge_scopes", ["public"])
    maximum = filters.get("max_security_level", "public")
    if maximum not in DATA_LEVELS:
        raise TenantIsolationError("知识查询的数据级别非法")
    permitted_levels = DATA_LEVELS[: min(DATA_LEVELS.index(maximum) + 1, 3)]
    public_library = and_(
        KnowledgeDoc.tenant_id.in_(public_library_owner_ids()),
        KnowledgeDoc.visibility == "public",
        KnowledgeDoc.security_level == "public",
        KnowledgeDoc.level.in_(["central", "provincial"]),
    )
    stmt = stmt.where(
        or_(KnowledgeDoc.tenant_id == tenant_id, public_library),
        KnowledgeDoc.is_deleted.is_(False),
        KnowledgeDoc.visibility.in_(scopes),
        KnowledgeDoc.security_level.in_(permitted_levels),
    )
    if not filters.get("include_future", False):
        stmt = stmt.where(KnowledgeDoc.effective_date <= date.today())
    if not filters.get("all_org_units", False):
        stmt = stmt.where(
            or_(
                KnowledgeDoc.visibility.in_(["public", "school"]),
                and_(
                    KnowledgeDoc.visibility.in_(["department", "branch"]),
                    KnowledgeDoc.doc_metadata["org_unit_id"]
                    .as_string()
                    .in_(
                        filters.get(
                            "org_unit_ids",
                            [filters["org_unit_id"]] if filters.get("org_unit_id") else [],
                        )
                    ),
                ),
            )
        )
    if chunks:
        stmt = stmt.where(
            EmbeddingChunk.is_deleted.is_(False),
            EmbeddingChunk.tenant_id == KnowledgeDoc.tenant_id,
        )
    if not filters.get("include_expired", False):
        stmt = stmt.where(
            KnowledgeDoc.status == "effective",
            or_(
                KnowledgeDoc.expiration_date.is_(None), KnowledgeDoc.expiration_date >= date.today()
            ),
        )
    elif filters.get("status"):
        stmt = stmt.where(KnowledgeDoc.status == filters["status"])
    # 公共库内容须经审核发布（T-KB-12）：未发布内容不参与检索与问答依据，
    # 只有知识库管理/审核界面显式要求查看待审内容时才放行。放行范围限定本租户：
    # 平台公共库的待审条目只对平台审核人可见，学校管理员看到的是空待审队列，
    # 避免把别的租户尚未审核的标题暴露出去。
    if not filters.get("include_unpublished", False):
        stmt = stmt.where(KnowledgeDoc.review_status == "published")
    else:
        stmt = stmt.where(
            or_(
                KnowledgeDoc.review_status == "published",
                KnowledgeDoc.tenant_id == tenant_id,
            )
        )
    if filters.get("doc_ids"):
        stmt = stmt.where(KnowledgeDoc.doc_id.in_(filters["doc_ids"]))
    if filters.get("security_level"):
        stmt = stmt.where(KnowledgeDoc.security_level == filters["security_level"])
    # 领域过滤：制度类文档作为通用依据始终保留，其余只取当前领域。
    domain = filters.get("domain")
    if domain:
        stmt = stmt.where(or_(KnowledgeDoc.domain == domain, KnowledgeDoc.domain == "policy"))
    return stmt


async def execute_knowledge_query(db: AsyncSession, stmt: Select) -> Result[Any]:
    """执行已明确授权的知识查询，允许公共库与当前租户的并集。"""
    with bypass_tenant_filter():
        return await db.execute(stmt)


def source_columns() -> tuple:
    """引用所需的真实来源字段。片段始终连接数据库主键。"""
    return (
        EmbeddingChunk.chunk_id,
        EmbeddingChunk.content,
        KnowledgeDoc.doc_id,
        EmbeddingChunk.article,
        EmbeddingChunk.sequence,
        KnowledgeDoc.title,
        KnowledgeDoc.file_name,
        KnowledgeDoc.issuer,
        KnowledgeDoc.doc_number,
        KnowledgeDoc.level,
        KnowledgeDoc.visibility,
        KnowledgeDoc.security_level,
        KnowledgeDoc.effective_date,
        KnowledgeDoc.expiration_date,
        KnowledgeDoc.status,
        KnowledgeDoc.authority,
        KnowledgeDoc.validity,
        # 内容修订号（知识库版本留痕 T-SEC-11）藏在条目元数据里，只能整列取出；
        # 引用条数与返回片段数同量级（top_k 级别），代价可控。
        KnowledgeDoc.doc_metadata,
    )


def source_metadata(row: Any, method: str) -> dict[str, Any]:
    metadata = getattr(row, "doc_metadata", None)
    metadata = metadata if isinstance(metadata, dict) else {}
    return {
        **{
            key: getattr(row, key, None)
            for key in (
                "title",
                "file_name",
                "issuer",
                "doc_number",
                "level",
                "visibility",
                "security_level",
                "effective_date",
                "expiration_date",
                "status",
                "authority",
                "validity",
            )
        },
        # 内容修订号：知识库版本留痕（T-SEC-11）要回答"引的是哪一版"；
        # 与条目接口同一口径（缺省 1），检索链路与展示不会各说各话。
        "content_revision": metadata.get("content_revision", 1),
        "retrieval_method": method,
    }
