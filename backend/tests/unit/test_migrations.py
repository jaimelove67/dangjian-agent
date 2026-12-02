"""迁移脚本离线渲染测试（不依赖真实数据库）

使用 Alembic offline 模式生成 SQL，验证迁移链可加载、且 002 迁移包含
中文全文检索相关 DDL。
"""

import io
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config


@pytest.fixture(scope="module")
def offline_sql() -> str:
    """生成 001 -> head 的离线 SQL

    以编程方式构造 Config（不读取 alembic.ini），避免 Windows 中文
    locale（GBK）解析 UTF-8 注释时出错。
    """
    backend = Path(__file__).resolve().parents[2]
    config = Config()
    # 用绝对路径，测试从仓库根或 backend/ 下跑结果一致
    config.set_main_option("script_location", str(backend / "migrations"))
    config.set_main_option("prepend_sys_path", str(backend))
    config.set_main_option(
        "sqlalchemy.url", "postgresql://user:pass@localhost:5432/party_agent_test"
    )
    buffer = io.StringIO()
    config.output_buffer = buffer
    command.upgrade(config, "head", sql=True)
    return buffer.getvalue()


def test_migration_chain_renders_core_tables(offline_sql):
    for table in (
        "tenants",
        "org_units",
        "users",
        "knowledge_docs",
        "audit_logs",
        "embedding_chunks",
        "qa_sessions",
        "member_profiles",
        "member_materials",
    ):
        assert f"CREATE TABLE {table}" in offline_sql


def test_chinese_fts_ddl_rendered(offline_sql):
    assert "pg_trgm" in offline_sql
    assert "chinese_zh" in offline_sql
    assert "ADD COLUMN IF NOT EXISTS search_vector tsvector" in offline_sql
    assert "ix_knowledge_docs_search_vector" in offline_sql
    assert "ix_knowledge_docs_title_trgm" in offline_sql


def test_league_eligibility_migration_renders_profile_and_audit_fields(offline_sql):
    assert "ALTER TABLE member_profiles ADD COLUMN birth_date DATE" in offline_sql
    assert "ALTER TABLE member_profiles ADD COLUMN league_joined_on DATE" in offline_sql
    assert (
        "ALTER TABLE member_league_recommendations ADD COLUMN eligibility_note VARCHAR(200)"
        in offline_sql
    )


def test_self_service_migration_has_explicit_account_and_retry_constraints(offline_sql):
    assert "ALTER TABLE member_profiles ADD COLUMN user_id" in offline_sql
    assert "uq_member_profiles_tenant_user UNIQUE (tenant_id, user_id)" in offline_sql
    assert (
        "uq_member_material_submission UNIQUE (tenant_id, user_id, submission_key)" in offline_sql
    )
    assert "DROP TABLE member_profiles" not in offline_sql


def test_material_review_migration_renders_reviewer_and_resubmission_fields(offline_sql):
    assert "ALTER TABLE member_materials ADD COLUMN reviewed_by VARCHAR(36)" in offline_sql
    assert "ALTER TABLE member_materials ADD COLUMN reviewed_at TIMESTAMP WITHOUT TIME ZONE" in offline_sql
    assert (
        "ALTER TABLE member_materials ADD COLUMN previous_material_id VARCHAR(36)"
        in offline_sql
    )
    assert "ix_member_materials_previous" in offline_sql
