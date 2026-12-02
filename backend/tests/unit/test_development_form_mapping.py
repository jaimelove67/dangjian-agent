"""学校《培养考察登记表》栏目映射的校验与导出。

纯函数测试：不连库、不调接口。锁四件事——
1. 引用不存在的材料编号必须报错，不能静默丢（否则那项材料永远显示未映射）；
2. 覆盖率按去重后的目录项算，学校拆栏不会把覆盖率"拆高"；
3. 未配置时 ``configured`` 为假、revision 为 0，前端能据此显示引导而不是空表；
4. 导出 CSV 带 BOM 且行数稳定（38 项一项不漏）。
"""

import pytest

from app.rules.archive_checklist import ARCHIVE_CHECKLIST
from app.services.development_form_mapping_service import (
    CSV_HEADER,
    ITEM_CODES,
    MAX_COLUMNS,
    MappingConflict,
    MappingValidationError,
    build_payload,
    check_revision,
    coverage,
    normalize_columns,
    to_csv,
)

ITEM_TOTAL = len(ARCHIVE_CHECKLIST)


def test_checklist_has_38_items():
    assert ITEM_TOTAL == 38
    assert len(ITEM_CODES) == 38
    assert ITEM_CODES[0] == "m01" and ITEM_CODES[-1] == "m38"


def test_normalize_keeps_order_and_fills_ids():
    columns = normalize_columns(
        [
            {"label": "培养考察记录", "codes": ["m13", "m14"]},
            {"id": "c9", "label": "转正申请", "codes": ["m34"], "note": "本人手写"},
        ]
    )
    assert [c["id"] for c in columns] == ["c1", "c9"]
    assert columns[0]["codes"] == ["m13", "m14"]
    assert columns[1]["note"] == "本人手写"


def test_normalize_dedupes_codes_within_column():
    columns = normalize_columns([{"label": "A", "codes": ["m01", "m01", " M02 "]}])
    assert columns[0]["codes"] == ["m01", "m02"]


def test_unknown_code_rejected_with_name():
    with pytest.raises(MappingValidationError) as exc:
        normalize_columns([{"label": "A", "codes": ["m99"]}])
    assert "m99" in str(exc.value)


def test_blank_label_rejected():
    with pytest.raises(MappingValidationError):
        normalize_columns([{"label": "   ", "codes": ["m01"]}])


def test_duplicate_label_rejected():
    with pytest.raises(MappingValidationError):
        normalize_columns([{"label": "A", "codes": []}, {"label": "A", "codes": ["m01"]}])


def test_too_many_columns_rejected():
    raw = [{"label": f"第{i}栏", "codes": []} for i in range(MAX_COLUMNS + 1)]
    with pytest.raises(MappingValidationError):
        normalize_columns(raw)


def test_column_without_codes_allowed():
    """学校可以先按表头铺栏目，材料稍后再挂；覆盖率会如实显示未映射。"""
    columns = normalize_columns([{"label": "支部意见", "codes": []}])
    assert columns[0]["codes"] == []


def test_coverage_counts_unique_items():
    columns = normalize_columns(
        [
            {"label": "A", "codes": ["m01", "m02"]},
            {"label": "B", "codes": ["m02", "m03"]},
        ]
    )
    result = coverage(columns)
    assert result["mapped"] == 3
    assert result["total"] == 38
    assert result["missing_codes"][0] == "m04"
    assert result["percent"] == round(3 * 100 / 38)


def test_coverage_empty_is_zero_percent():
    result = coverage([])
    assert result["mapped"] == 0
    assert result["percent"] == 0


def test_payload_unconfigured():
    payload = build_payload(None)
    assert payload["configured"] is False
    assert payload["revision"] == 0
    assert len(payload["items"]) == 38
    assert payload["items"][0]["column_labels"] == []
    assert payload["coverage"]["mapped"] == 0


class _Row:
    """替身：只带 build_payload 需要的字段。"""

    form_name = "培养考察登记表"
    form_issuer = "湘大组〔2025〕3 号"
    note = "按季度填写"
    revision = 2
    columns = [
        {"id": "c1", "label": "培养考察记录", "codes": ["m13", "m14"], "note": ""},
        {"id": "c2", "label": "半年考察意见", "codes": ["m14"], "note": "两份材料共用"},
    ]


def test_payload_marks_every_column():
    payload = build_payload(_Row())
    assert payload["configured"] is True
    item = next(i for i in payload["items"] if i["code"] == "m14")
    assert item["column_labels"] == ["培养考察记录", "半年考察意见"]
    assert payload["coverage"]["mapped"] == 2


def test_revision_conflict_message():
    with pytest.raises(MappingConflict) as exc:
        check_revision(3, 2)
    assert exc.value.current_revision == 3
    assert "3" in str(exc.value)


def test_revision_missing_rejected():
    with pytest.raises(MappingValidationError):
        check_revision(0, None)


def test_revision_ok():
    check_revision(0, 0)
    check_revision(5, 5)


def test_csv_has_all_items_and_bom():
    payload = build_payload(_Row())
    content = to_csv(payload)
    assert content.startswith(b"\xef\xbb\xbf")
    text = content.decode("utf-8-sig")
    lines = [line for line in text.splitlines() if line.strip()]
    # 3 行抬头 + 表头 + 38 行明细
    assert len(lines) == 3 + 1 + ITEM_TOTAL
    assert "未映射" in text
    assert CSV_HEADER[2] == "材料名称"
    assert "培养考察记录" in text
