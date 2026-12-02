"""按名单批量开通登录账号：清单解析、档案匹配与模板生成。

只做纯逻辑与文件读写，不碰数据库会话；授权、建号、审计由 `api/v1/admin.py`
的批量端点复用单条开户端点完成，保证两条路径的校验口径完全一致。

清单口径（与「导出名单」保持同样的列名习惯）：

- 姓名：必填，须与已导入的党员档案完全一致。
- 组织：可空；同名档案不止一份时必须填写，用于区分支部。
- 登录账号：可空；留空时沿用单条开户的兜底规则（用档案里的身份证号）。
- 角色：可空；留空时按档案当前阶段推导，入党申请人为 applicant，其余为 member。
- 初始密码：可空；留空时用请求里的统一初始密码。
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADERS = ("姓名", "组织", "登录账号", "角色", "初始密码")
ALIASES = {
    "姓名": ("姓名", "名字", "name"),
    "组织": ("组织", "支部", "所属组织", "所属支部", "org"),
    "登录账号": ("登录账号", "账号", "学号", "工号", "username"),
    "角色": ("角色", "业务角色", "role"),
    "初始密码": ("初始密码", "密码", "password"),
}
VALID_ROLES = {"member", "applicant"}
# 单个清单的行数上限：一次批量建号涉及逐行审计，过大的文件应当分批执行。
MAX_BULK_ROWS = 500
# 参与匹配的档案上限：只用于判断同名冲突，超出说明该租户应改用更精确的清单。
MAX_PROFILE_ROWS = 20000


class BulkSheetError(ValueError):
    """清单文件本身不可用（格式、表头、空表）。"""


@dataclass
class BulkRow:
    row_no: int
    name: str = ""
    org: str = ""
    username: str = ""
    role: str = ""
    password: str = ""


@dataclass
class ProfileBrief:
    id: str
    name: str
    org_name: str
    stage: str
    user_id: str = ""


def _cell_text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value or "").strip()


def _alias_index(header: Sequence[Any]) -> dict[str, int]:
    index: dict[str, int] = {}
    for position, cell in enumerate(header):
        label = _cell_text(cell)
        if not label:
            continue
        for canonical, aliases in ALIASES.items():
            if label in aliases and canonical not in index:
                index[canonical] = position
    return index


def read_rows(content: bytes) -> list[BulkRow]:
    """解析上传的 .xlsx，返回逐行数据；表头错误直接整体报错。"""
    try:
        workbook = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    except Exception as exc:  # openpyxl 对坏文件抛出的异常类型不统一
        raise BulkSheetError(f"无法读取该文件，请使用系统提供的 .xlsx 模板（{exc}）") from exc

    sheet = (
        workbook["账号清单"] if "账号清单" in workbook.sheetnames else workbook.worksheets[0]
    )
    rows = sheet.iter_rows(values_only=True)
    try:
        header = next(rows)
    except StopIteration:
        raise BulkSheetError("清单是空的：请先下载模板再填写") from None

    index = _alias_index(header)
    if "姓名" not in index:
        raise BulkSheetError(
            f"清单缺少「姓名」列：表头应为 {'、'.join(HEADERS)}；如需下载模板请点「下载模板」"
        )

    def take(cells: Sequence[Any], column: str) -> str:
        position = index.get(column)
        if position is None or position >= len(cells):
            return ""
        return _cell_text(cells[position])

    result: list[BulkRow] = []
    for offset, cells in enumerate(rows, start=2):
        if cells is None or all(_cell_text(cell) == "" for cell in cells):
            continue
        result.append(
            BulkRow(
                row_no=offset,
                name=take(cells, "姓名"),
                org=take(cells, "组织"),
                username=take(cells, "登录账号"),
                role=take(cells, "角色").lower(),
                password=take(cells, "初始密码"),
            )
        )
        if len(result) > MAX_BULK_ROWS:
            raise BulkSheetError(
                f"清单超过单次上限 {MAX_BULK_ROWS} 行：请分批上传，避免一次提交过多账号"
            )
    if not result:
        raise BulkSheetError("清单里没有数据行：请从第 2 行开始填写姓名")
    return result


def match_profile(
    row: BulkRow, profiles: Iterable[ProfileBrief]
) -> tuple[ProfileBrief | None, str]:
    """按姓名（必要时加组织）定位唯一档案；返回 (档案, 问题说明)。"""
    candidates = [item for item in profiles if item.name == row.name]
    if row.org:
        narrowed = [
            item
            for item in candidates
            if item.org_name == row.org or row.org in item.org_name or item.org_name in row.org
        ]
        if narrowed:
            candidates = narrowed
        elif candidates:
            return None, f"名册中「{row.name}」不在组织「{row.org}」下"
    if not candidates:
        return None, "名册中找不到该姓名，请先在「党员档案」导入名册"
    if len(candidates) > 1:
        names = "、".join(sorted({item.org_name for item in candidates if item.org_name}))
        return None, f"同名档案有多份（{names}），请在「组织」列填写支部全称"
    return candidates[0], ""


def build_template() -> bytes:
    """生成含「账号清单」与「填写说明」两个工作表的模板文件。"""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "账号清单"
    sheet.append(HEADERS)
    fill = PatternFill("solid", fgColor="F2F3F5")
    for column, _ in enumerate(HEADERS, start=1):
        cell = sheet.cell(row=1, column=column)
        cell.font = Font(bold=True)
        cell.fill = fill
        cell.alignment = Alignment(horizontal="center")
    sheet.append(["张三", "信息工程学院学生第一党支部", "2024010101", "", ""])
    sheet.append(["李四", "信息工程学院学生第二党支部", "2024010102", "applicant", ""])
    for column, width in enumerate((14, 34, 18, 12, 16), start=1):
        sheet.column_dimensions[get_column_letter(column)].width = width

    guide = workbook.create_sheet("填写说明")
    for line in (
        "填写说明",
        "",
        "1. 「姓名」必填，须与已导入的党员档案完全一致。",
        "2. 「组织」可留空；同一支部有同名人员时必须填写支部全称，用于区分档案。",
        "3. 「登录账号」可留空：留空时用档案里的身份证号；档案没有身份证号则会报错，请填学号或工号。",
        "4. 「角色」可留空：入党申请人为 applicant，入党积极分子及以后为 member。",
        "5. 「初始密码」可留空：留空时用页面上的统一初始密码。密码 8–72 位。",
        "6. 只会开通账号并绑定本人档案，不改阶段、不导材料；已有账号的人员自动跳过。",
        "7. 建议先点「预检」，确认逐行结果无误后再点「执行开通」。",
        f"8. 单次最多 {MAX_BULK_ROWS} 行，超出请分批上传。",
    ):
        guide.append([line])
    guide.column_dimensions["A"].width = 96

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
