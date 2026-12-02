"""批量开户清单的解析与档案匹配。

纯函数测试：不连库、不调接口，只验证「Excel ↔ 行数据」与同名匹配的判定，
接口层是否真的建号由端到端流程覆盖（逐行复用单条开户端点）。
"""

import io

import pytest
from openpyxl import Workbook

from app.services.bulk_account_service import (
    HEADERS,
    MAX_BULK_ROWS,
    BulkSheetError,
    ProfileBrief,
    build_template,
    match_profile,
    read_rows,
)


def workbook_bytes(rows, headers=HEADERS) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "账号清单"
    sheet.append(list(headers))
    for row in rows:
        sheet.append(list(row))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_read_rows_uses_header_aliases_and_skips_blank_rows():
    content = workbook_bytes(
        [
            ["张三", "教工第一党支部", "2024001", "", ""],
            ["", "", "", "", ""],
            ["李四", "", "", "APPLICANT", "Init@2026"],
        ],
        headers=["姓名", "支部", "学号", "业务角色", "密码"],
    )
    rows = read_rows(content)
    assert [row.name for row in rows] == ["张三", "李四"]
    assert rows[0].username == "2024001"
    # 角色统一小写，避免表单里写 "Applicant" 被判成非法值
    assert rows[1].role == "applicant"
    assert rows[1].password == "Init@2026"
    assert rows[0].row_no == 2


def test_read_rows_accepts_name_alias():
    rows = read_rows(workbook_bytes([["张三"]], headers=["名字"]))
    assert rows[0].name == "张三"


def test_read_rows_rejects_sheet_without_name_alias():
    with pytest.raises(BulkSheetError, match="姓名"):
        read_rows(workbook_bytes([["张三"]], headers=["人员", "组织"]))


def test_read_rows_rejects_empty_sheet():
    with pytest.raises(BulkSheetError, match="没有数据行"):
        read_rows(workbook_bytes([]))


def test_read_rows_rejects_bad_file():
    with pytest.raises(BulkSheetError, match="无法读取"):
        read_rows(b"not a workbook")


def test_read_rows_caps_row_count():
    rows = [[f"人员{index}"] for index in range(MAX_BULK_ROWS + 1)]
    with pytest.raises(BulkSheetError, match="上限"):
        read_rows(workbook_bytes(rows))


def test_template_round_trip_keeps_sample_rows():
    rows = read_rows(build_template())
    assert [row.name for row in rows] == ["张三", "李四"]


def profiles():
    return [
        ProfileBrief(id="1", name="张三", org_name="教工第一党支部", stage="applicant"),
        ProfileBrief(id="2", name="张三", org_name="学生第二党支部", stage="member"),
        ProfileBrief(id="3", name="李四", org_name="教工第一党支部", stage="member", user_id="u1"),
    ]


def row(name, org=""):
    from app.services.bulk_account_service import BulkRow

    return BulkRow(row_no=2, name=name, org=org)


def test_match_profile_needs_org_when_same_name_repeats():
    profile, problem = match_profile(row("张三"), profiles())
    assert profile is None
    assert "同名档案有多份" in problem
    assert "学生第二党支部" in problem


def test_match_profile_narrows_by_org():
    profile, problem = match_profile(row("张三", "学生第二党支部"), profiles())
    assert problem == ""
    assert profile is not None and profile.id == "2"


def test_match_profile_rejects_org_mismatch():
    profile, problem = match_profile(row("李四", "学生第二党支部"), profiles())
    assert profile is None
    assert "不在组织" in problem


def test_match_profile_reports_missing_person():
    profile, problem = match_profile(row("王五"), profiles())
    assert profile is None
    assert "导入名册" in problem
