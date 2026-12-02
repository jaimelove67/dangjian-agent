"""按名册批量开通登录账号（走真实管理接口，幂等）

前提：人员名册已经通过「组织与党员 → 党员档案与材料 → 导入名册」导入，档案存在。
本脚本只做"档案 → 账号"这一步：按姓名（必要时加组织）匹配档案，调用 POST /admin/users
建号并在同一事务内绑定本人档案；已有账号的档案直接跳过，重复运行不会建出重复账号。

用法：

    # 1. 先生成填写模板（列：姓名、组织、登录账号、角色、初始密码）
    python backend/scripts/bulk_accounts.py --init-template accounts.xlsx

    # 2. 预检：只匹配、不建号，逐行报错
    python backend/scripts/bulk_accounts.py --file accounts.xlsx \\
        --base-url http://127.0.0.1:18000/api/v1 \\
        --username school_admin --password '<学校管理员口令>' --dry-run

    # 3. 正式建号，结果另存 CSV 备查
    python backend/scripts/bulk_accounts.py --file accounts.xlsx \\
        --base-url http://127.0.0.1:18000/api/v1 \\
        --username school_admin --password '<学校管理员口令>' \\
        --default-password 'Init@2026' --out accounts-result.csv

账号与角色口径：
- 登录账号留空时，由服务端用档案里已登记的身份证号作登录账号；档案没有身份证号会报错，
  这时请在清单里填学号或工号。
- 角色留空时按档案当前阶段推导：入党申请人为 applicant，其余（积极分子及以后）为 member。
- 初始密码留空时用 --default-password；两边都没有则该行报错。
  系统没有"首次登录强制改密"，初始密码须线下告知本人并提醒尽快修改。

安全边界：脚本不改档案、不改阶段、不导入材料；口令只在内存中使用，不写日志、不进 CSV。
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

TEMPLATE_HEADERS = ("姓名", "组织", "登录账号", "角色", "初始密码")
HEADER_ALIASES = {
    "姓名": ("姓名", "名字", "name"),
    "组织": ("组织", "支部", "所属组织", "org"),
    "登录账号": ("登录账号", "账号", "学号", "工号", "username"),
    "角色": ("角色", "业务角色", "role"),
    "初始密码": ("初始密码", "密码", "password"),
}
VALID_ROLES = {"member", "applicant"}
ROLE_BY_STAGE = {"applicant": "applicant"}
MAX_ROSTER_PAGE = 100


class BulkError(RuntimeError):
    """整份清单或整体流程不可继续。"""


@dataclass
class AccountRow:
    row_no: int
    name: str = ""
    org: str = ""
    username: str = ""
    role: str = ""
    password: str = ""
    status: str = "待处理"  # 已创建 / 已存在跳过 / 失败 / 预检通过
    detail: str = ""


@dataclass
class Profile:
    id: str
    name: str
    org_name: str
    org_unit_id: str
    stage: str
    user_id: str = ""


@dataclass
class Result:
    created: int = 0
    skipped: int = 0
    failed: int = 0
    rows: list[AccountRow] = field(default_factory=list)


def build_template(path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "账号清单"
    sheet.append(TEMPLATE_HEADERS)
    fill = PatternFill("solid", fgColor="F2F3F5")
    for column, _ in enumerate(TEMPLATE_HEADERS, start=1):
        cell = sheet.cell(row=1, column=column)
        cell.font = Font(bold=True)
        cell.fill = fill
        cell.alignment = Alignment(horizontal="center")
    sheet.append(["张三", "信息工程学院学生第一党支部", "2024010101", "", ""])
    sheet.append(["李四", "信息工程学院学生第一党支部", "2024010102", "applicant", ""])
    widths = (14, 34, 18, 12, 16)
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    guide = workbook.create_sheet("填写说明")
    for line in (
        "填写说明",
        "",
        "1. 「姓名」必填，须与已导入的名册完全一致。",
        "2. 「组织」建议填写支部全称；同一支部有同名人员时必须填写，用于区分档案。",
        "3. 「登录账号」可留空：留空时用档案里的身份证号；档案没有身份证号则该行报错，请填学号或工号。",
        "4. 「角色」可留空：入党申请人为 applicant，积极分子及以后为 member。",
        "5. 「初始密码」可留空：留空时用 --default-password；两者都没有则该行报错。密码 8–72 位。",
        "6. 脚本只开通账号并绑定本人档案，不改阶段、不导材料；已有账号的档案自动跳过。",
        "7. 建议先 --dry-run 预检，确认清单无误再正式执行。",
    ):
        guide.append([line])
    guide.column_dimensions["A"].width = 96
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    print(f"已生成模板：{path}")


def _alias_index(header: list[str]) -> dict[str, int]:
    index: dict[str, int] = {}
    for position, cell in enumerate(header):
        label = str(cell or "").strip()
        if not label:
            continue
        for canonical, aliases in HEADER_ALIASES.items():
            if label in aliases and canonical not in index:
                index[canonical] = position
    return index


def read_rows(path: Path) -> list[AccountRow]:
    try:
        workbook = load_workbook(path, data_only=True, read_only=True)
    except FileNotFoundError:
        raise BulkError(f"找不到清单文件：{path}") from None
    except Exception as exc:
        raise BulkError(f"无法读取 {path.name}：请用 .xlsx 格式（{exc}）") from None

    sheet = workbook["账号清单"] if "账号清单" in workbook.sheetnames else workbook.worksheets[0]
    rows = sheet.iter_rows(values_only=True)
    try:
        header = [str(cell or "").strip() for cell in next(rows)]
    except StopIteration:
        raise BulkError("清单是空的：请先用 --init-template 生成模板再填写") from None

    index = _alias_index(header)
    missing = [name for name in ("姓名",) if name not in index]
    if missing:
        raise BulkError(
            f"清单缺少列：{'、'.join(missing)}；表头应包含 {'、'.join(TEMPLATE_HEADERS)}"
        )

    def take(cells: tuple, column: str) -> str:
        position = index.get(column)
        if position is None or position >= len(cells):
            return ""
        value = cells[position]
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value or "").strip()

    result: list[AccountRow] = []
    for offset, cells in enumerate(rows, start=2):
        if cells is None or all(str(cell or "").strip() == "" for cell in cells):
            continue
        result.append(
            AccountRow(
                row_no=offset,
                name=take(cells, "姓名"),
                org=take(cells, "组织"),
                username=take(cells, "登录账号"),
                role=take(cells, "角色").lower(),
                password=take(cells, "初始密码"),
            )
        )
    if not result:
        raise BulkError("清单里没有数据行：请从第 2 行开始填写")
    return result


class Client:
    def __init__(self, base_url: str, username: str, password: str) -> None:
        self.client = httpx.Client(base_url=base_url.rstrip("/"), timeout=60.0)
        response = self.client.post("/auth/login", json={"username": username, "password": password})
        if response.status_code != 200:
            raise BulkError(f"登录失败（{response.status_code}）：{_message(response)}")
        token = (response.json().get("data") or {}).get("access_token")
        if not token:
            raise BulkError("登录成功但未返回访问令牌，请确认接口地址是否为 /api/v1")
        self.client.headers["Authorization"] = f"Bearer {token}"

    def roster(self) -> list[Profile]:
        profiles: list[Profile] = []
        page = 1
        while True:
            response = self.client.get(
                "/member/roster", params={"page": page, "page_size": MAX_ROSTER_PAGE}
            )
            if response.status_code != 200:
                raise BulkError(f"读取名册失败（{response.status_code}）：{_message(response)}")
            data = response.json().get("data") or {}
            items = data.get("items") or []
            for item in items:
                profiles.append(
                    Profile(
                        id=str(item.get("id")),
                        name=str(item.get("name") or ""),
                        org_name=str(item.get("org_name") or ""),
                        org_unit_id=str(item.get("org_unit_id") or ""),
                        stage=str(item.get("stage") or ""),
                        user_id=str(item.get("user_id") or ""),
                    )
                )
            total = int(data.get("total") or 0)
            if not items or len(profiles) >= total:
                break
            page += 1
        return profiles

    def create_account(self, row: AccountRow, profile: Profile, role: str, password: str) -> None:
        body: dict[str, object] = {
            "name": profile.name,
            "password": password,
            "role": role,
            "member_id": profile.id,
            "org_unit_id": profile.org_unit_id,
        }
        if row.username:
            body["username"] = row.username
        response = self.client.post("/admin/users", json=body)
        if response.status_code != 201:
            raise BulkError(f"{response.status_code}：{_message(response)}")

    def close(self) -> None:
        self.client.close()


def _message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:200]
    detail = payload.get("detail", payload.get("message"))
    if isinstance(detail, dict):
        return str(detail.get("message") or detail)
    if isinstance(detail, list):
        return "；".join(str(item.get("msg") if isinstance(item, dict) else item) for item in detail)
    return str(detail or payload)[:300]


def match_profile(row: AccountRow, profiles: list[Profile]) -> tuple[Profile | None, str]:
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
        return None, "名册中找不到该姓名，请先通过「导入名册」登记档案"
    if len(candidates) > 1:
        names = "、".join(sorted({item.org_name for item in candidates}))
        return None, f"同名档案有多份（{names}），请在「组织」列填写支部全称"
    return candidates[0], ""


def run(client: Client, rows: list[AccountRow], default_password: str, dry_run: bool) -> Result:
    profiles = client.roster()
    if not profiles:
        raise BulkError("当前账号范围内没有名册数据，请先导入人员名册")
    result = Result()
    seen_usernames: dict[str, int] = {}

    for row in rows:
        if not row.name:
            row.status, row.detail = "失败", "姓名为空"
            result.failed += 1
            result.rows.append(row)
            continue
        if row.role and row.role not in VALID_ROLES:
            row.status, row.detail = "失败", f"角色只能是 {'/'.join(sorted(VALID_ROLES))}，收到「{row.role}」"
            result.failed += 1
            result.rows.append(row)
            continue
        if row.username:
            if " " in row.username:
                row.status, row.detail = "失败", "登录账号不能含空格"
                result.failed += 1
                result.rows.append(row)
                continue
            if row.username in seen_usernames:
                row.status, row.detail = "失败", f"与第 {seen_usernames[row.username]} 行登录账号重复"
                result.failed += 1
                result.rows.append(row)
                continue
            seen_usernames[row.username] = row.row_no
        password = row.password or default_password
        if not password:
            row.status, row.detail = "失败", "没有初始密码：请填写或传 --default-password"
            result.failed += 1
            result.rows.append(row)
            continue
        if not 8 <= len(password) <= 72:
            row.status, row.detail = "失败", "初始密码须 8–72 位"
            result.failed += 1
            result.rows.append(row)
            continue

        profile, problem = match_profile(row, profiles)
        if problem:
            row.status, row.detail = "失败", problem
            result.failed += 1
            result.rows.append(row)
            continue
        assert profile is not None
        if profile.user_id:
            row.status, row.detail = "已存在跳过", f"档案已关联账号（{profile.org_name}）"
            result.skipped += 1
            result.rows.append(row)
            continue

        role = row.role or ROLE_BY_STAGE.get(profile.stage, "member")
        if dry_run:
            row.status = "预检通过"
            row.detail = f"{profile.org_name} · {profile.stage} · 角色 {role}"
            result.rows.append(row)
            continue
        try:
            client.create_account(row, profile, role, password)
        except BulkError as exc:
            row.status, row.detail = "失败", str(exc)
            result.failed += 1
        else:
            row.status, row.detail = "已创建", f"{profile.org_name} · {profile.stage} · 角色 {role}"
            result.created += 1
        result.rows.append(row)
    return result


def write_csv(path: Path, rows: list[AccountRow]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("行号", "姓名", "组织", "登录账号", "角色", "结果", "说明"))
        for row in rows:
            writer.writerow(
                (row.row_no, row.name, row.org, row.username, row.role, row.status, row.detail)
            )


def main() -> int:
    parser = argparse.ArgumentParser(description="按名册批量开通登录账号")
    parser.add_argument("--file", type=Path, help="账号清单 .xlsx")
    parser.add_argument("--init-template", type=Path, metavar="PATH", help="生成清单模板后退出")
    parser.add_argument("--base-url", default="http://127.0.0.1:18000/api/v1", help="后端接口地址")
    parser.add_argument("--username", help="执行开通的管理员账号（学校管理员）")
    parser.add_argument("--password", help="管理员口令，建议用环境变量 BULK_ADMIN_PASSWORD 传入")
    parser.add_argument("--default-password", default="", help="清单未填初始密码时使用的统一初始密码")
    parser.add_argument("--dry-run", action="store_true", help="只匹配预检，不建号")
    parser.add_argument("--out", type=Path, help="结果 CSV 输出路径")
    args = parser.parse_args()

    if args.init_template:
        build_template(args.init_template)
        return 0
    if not args.file:
        parser.error("请指定 --file 清单，或使用 --init-template 生成模板")

    password = args.password or os.environ.get("BULK_ADMIN_PASSWORD", "")
    if not password:
        print("缺少管理员口令：请用 --password 或环境变量 BULK_ADMIN_PASSWORD 传入", file=sys.stderr)
        return 2

    try:
        rows = read_rows(args.file)
    except BulkError as exc:
        print(f"清单不可用：{exc}", file=sys.stderr)
        return 2

    print(f"清单 {args.file.name}：{len(rows)} 行；模式：{'预检' if args.dry_run else '正式开通'}")
    client = Client(args.base_url, args.username, password)
    try:
        result = run(client, rows, args.default_password, args.dry_run)
    except BulkError as exc:
        print(f"执行中断：{exc}", file=sys.stderr)
        return 1
    finally:
        client.close()

    for row in result.rows:
        print(f"  第 {row.row_no} 行 {row.name or '（空姓名）'}：{row.status}　{row.detail}")
    if args.dry_run:
        ready = sum(1 for row in result.rows if row.status == "预检通过")
        print(
            f"预检完成：可开通 {ready} 行，已存在跳过 {result.skipped} 行，失败 {result.failed} 行。"
            "确认无误后去掉 --dry-run 再执行。"
        )
    else:
        print(
            f"完成：新建 {result.created} 个账号，跳过 {result.skipped} 个（已有账号），失败 {result.failed} 行。"
        )
    if args.out:
        write_csv(args.out, result.rows)
        print(f"结果已写入 {args.out}")
    return 0 if result.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
