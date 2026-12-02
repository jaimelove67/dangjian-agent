"""党费台账的解析与口径换算。

纯函数测试：不连库、不调接口。重点锁三件事——
1. 月份只接受明确写法，写不清就报错，不猜；
2. 金额去掉币种与千分位后按两位小数归一；
3. 覆盖率分母为 0 时返回 0，不返回 NaN 或 100%。
"""

import io

import pytest
from openpyxl import Workbook

from app.core.security import Permission, has_permission
from app.models.user import UserRole
from app.services.party_fee_service import (
    HEADERS,
    FeeSheetError,
    coverage,
    current_period,
    normalize_period,
    parse_amount,
    parse_paid_at,
    read_rows,
)


def csv_bytes(text: str) -> bytes:
    return text.encode("utf-8-sig")


def workbook_bytes(rows, headers=HEADERS) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(list(headers))
    for row in rows:
        sheet.append(list(row))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class TestPeriod:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("2026-11", "2026-11"),
            ("2026/11", "2026-11"),
            ("2026.11", "2026-11"),
            ("2026年11月", "2026-11"),
            ("202611", "2026-11"),
            ("2026-1", "2026-01"),
            (" 2026-06 ", "2026-06"),
        ],
    )
    def test_normalize_accepts_common_forms(self, raw, expected):
        assert normalize_period(raw) == expected

    @pytest.mark.parametrize("raw", ["", "  ", "2026-13", "2026-00", "2026", "abc", "2026-11-05"])
    def test_normalize_rejects_ambiguous(self, raw):
        with pytest.raises(ValueError):
            normalize_period(raw)

    def test_current_period_is_year_month(self):
        assert len(current_period()) == 7
        assert normalize_period(current_period()) == current_period()


class TestAmount:
    @pytest.mark.parametrize(
        "raw,expected",
        [("15", "15.00"), ("15.5", "15.50"), ("¥1,234.56", "1234.56"), ("0.2", "0.20"), (" 8 元", "8.00")],
    )
    def test_parse_amount_normalizes(self, raw, expected):
        assert str(parse_amount(raw)) == expected

    @pytest.mark.parametrize("raw", ["", "abc", "-5", "十元"])
    def test_parse_amount_rejects(self, raw):
        with pytest.raises(ValueError):
            parse_amount(raw)

    def test_paid_at_defaults_to_first_day(self):
        value = parse_paid_at("", "2026-07")
        assert (value.year, value.month, value.day) == (2026, 7, 1)

    def test_paid_at_accepts_slash_format(self):
        assert parse_paid_at("2026/07/09", "2026-07").day == 9


class TestCoverage:
    def test_zero_expected_returns_zero_not_nan(self):
        assert coverage(0, 0) == 0.0

    def test_partial(self):
        assert coverage(3, 4) == 0.75

    def test_cannot_exceed_one(self):
        assert coverage(5, 4) == 1.0


class TestReadRows:
    def test_csv_with_alias_headers(self):
        content = csv_bytes("姓名,支部,月份,金额\n张三,一支部,2026-11,0.2\n")
        rows = read_rows(content)
        assert len(rows) == 1
        assert rows[0].name == "张三"
        assert rows[0].period == "2026-11"

    def test_skips_blank_lines(self):
        content = csv_bytes("姓名,组织,月份,金额\n张三,,2026-11,15\n,,,\n")
        assert len(read_rows(content)) == 1

    def test_missing_required_columns(self):
        with pytest.raises(FeeSheetError) as error:
            read_rows(csv_bytes("姓名,备注\n张三,无\n"))
        assert "月份" in str(error.value) and "金额" in str(error.value)

    def test_empty_sheet(self):
        with pytest.raises(FeeSheetError):
            read_rows(csv_bytes("姓名,月份,金额\n"))

    def test_xlsx_supported(self):
        content = workbook_bytes([("李四", "二支部", "20230002", "2026-11", "0.20", "2026-11-05", "微信", "")])
        rows = read_rows(content)
        assert rows[0].name == "李四"
        assert rows[0].method == "微信"

    def test_gbk_encoded_csv(self):
        content = "姓名,月份,金额\n王五,2026-11,5\n".encode("gb18030")
        assert read_rows(content)[0].name == "王五"


class TestPermissions:
    def test_member_can_read_own_fee(self):
        assert has_permission(UserRole.MEMBER, Permission.PARTY_FEE_SELF)

    def test_applicant_has_no_fee_permission(self):
        # 申请人尚未成为党员，不缴党费；这条挡住"菜单一致就放开"的改法
        assert not has_permission(UserRole.APPLICANT, Permission.PARTY_FEE_SELF)
        assert not has_permission(UserRole.APPLICANT, Permission.PARTY_FEE_QUERY)

    def test_branch_secretary_can_manage(self):
        assert has_permission(UserRole.BRANCH_SECRETARY, Permission.PARTY_FEE_QUERY)
        assert has_permission(UserRole.BRANCH_SECRETARY, Permission.PARTY_FEE_MANAGE)

    def test_member_cannot_manage(self):
        assert not has_permission(UserRole.MEMBER, Permission.PARTY_FEE_MANAGE)
        assert not has_permission(UserRole.MEMBER, Permission.PARTY_FEE_QUERY)
