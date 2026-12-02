"""党费外部数据源适配（二期）。

纯函数测试：不发真实请求。重点锁四件事——
1. 字段映射必须显式声明，配错字段名要报错而不是静默取空；
2. 对方不回月份时用请求月份兜底，不能留空导致整批“月份不合法”；
3. 取不到明细数组必须报错，不能当成“本月没人缴”；
4. 未配置数据源时明确不可用，不静默降级。
"""

import pytest

from app.services.party_fee_source import (
    STANDARD_FIELDS,
    FeeSourceError,
    pick_array,
    rows_from_items,
    source_enabled,
)


class TestRowsFromItems:
    def test_standard_names_work_without_mapping(self):
        rows = rows_from_items(
            [{"name": "张三", "amount": "15.00", "period": "2026-12", "method": "微信"}],
            None,
            period="2026-12",
        )
        assert len(rows) == 1
        assert rows[0].name == "张三"
        assert rows[0].amount == "15.00"
        assert rows[0].method == "微信"
        assert rows[0].row_no == 1

    def test_mapping_renames_source_fields(self):
        rows = rows_from_items(
            [{"xm": "李四", "je": 12.5, "yf": "2026-11"}],
            {"name": "xm", "amount": "je", "period": "yf"},
            period="2026-12",
        )
        assert (rows[0].name, rows[0].amount, rows[0].period) == ("李四", "12.5", "2026-11")

    def test_period_falls_back_to_requested_month(self):
        """按月拉取的接口通常不回填月份，缺了就补请求月份。"""
        rows = rows_from_items([{"name": "王五"}], None, period="2026-11")
        assert rows[0].period == "2026-11"

    def test_missing_source_field_becomes_empty_not_error(self):
        """配了映射但对方这条没给值：留空交给后续校验报行号，不在映射层中断整批。"""
        rows = rows_from_items([{"name": "赵六"}], {"amount": "money"}, period="2026-12")
        assert rows[0].amount == ""

    def test_unknown_standard_field_rejected(self):
        with pytest.raises(FeeSourceError) as exc:
            rows_from_items([], {"bad_field": "x"})
        assert "bad_field" in str(exc.value)

    def test_none_and_float_normalized(self):
        rows = rows_from_items(
            [{"name": None, "amount": 15.0, "note": None}], None, period="2026-12"
        )
        assert rows[0].name == ""
        assert rows[0].amount == "15"
        assert rows[0].note == ""

    def test_row_no_follows_source_order(self):
        rows = rows_from_items([{"name": "a"}, {"name": "b"}, {"name": "c"}], period="2026-12")
        assert [r.row_no for r in rows] == [1, 2, 3]

    def test_non_object_item_rejected(self):
        with pytest.raises(FeeSourceError):
            rows_from_items([["数组不是对象"]], None, period="2026-12")


class TestPickArray:
    def test_nested_path(self):
        assert pick_array({"data": {"items": [1, 2]}}, "data.items") == [1, 2]

    def test_root_array(self):
        assert pick_array([{"a": 1}], "") == [{"a": 1}]

    def test_missing_path_raises(self):
        with pytest.raises(FeeSourceError) as exc:
            pick_array({"data": {}}, "data.items")
        assert "data.items" in str(exc.value) or "items" in str(exc.value)

    def test_non_array_raises(self):
        with pytest.raises(FeeSourceError):
            pick_array({"data": {"items": "不是数组"}}, "data.items")

    def test_items_wrapper_tolerated(self):
        """有的接口是 {"result": {"items": [...]}}，多一层 items 包装要能认。"""
        assert pick_array({"result": {"items": [3]}}, "result") == [3]


class TestSourceEnabled:
    def test_disabled_by_default(self):
        # 测试环境没有配 PARTY_FEE_SOURCE_URL，默认必须是关闭的
        assert source_enabled() is False

    def test_standard_fields_are_documented_order(self):
        assert STANDARD_FIELDS == (
            "name",
            "org",
            "member_no",
            "period",
            "amount",
            "paid_at",
            "method",
            "note",
        )
