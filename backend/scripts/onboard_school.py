"""新学校开户：租户 → 组织树 → 账号（走真实管理接口，幂等）

用途：补齐「开通租户不建组织、前端又没有新增组织表单」这一步。平台管理员配好一份
JSON 清单后运行，脚本会按依赖顺序建学校租户、学校/院系/支部三级组织和管理账号；
重复运行时已存在的对象跳过，不会重复建。

    # 预检：只校验清单并打印计划，不写任何数据
    python backend/scripts/onboard_school.py --spec onboard.json --dry-run

    # 正式执行（平台管理员口令）
    python backend/scripts/onboard_school.py --spec onboard.json \
        --admin-password '<平台管理员口令>'

    # 对着已部署的服务执行
    python backend/scripts/onboard_school.py --spec onboard.json \
        --base-url http://129.204.32.148:18000/api/v1 --admin-password '...'

清单格式见 `onboard_school.example.json`。脚本只做开户（租户、组织、账号），不写业务
数据：名册导入、学校业务参数、电子记录效力确认仍由学校管理员在页面办理。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

# 与后端 identity_service 保持同一口径：这些约束在本地先校验一遍，
# 免得清单有问题时写到一半才被服务端 422 拦下。
ROLE_ORG_TYPES: dict[str, set[str]] = {
    "school_admin": {"school"},
    "department_admin": {"department"},
    "branch_secretary": {"branch"},
    # 组织员在系统里是支部组织委员，只挂支部；院系组织员请建 department_admin 账号。
    "organizer": {"branch"},
    "member": {"branch"},
    "applicant": {"branch"},
}
ORG_PARENTS: dict[str, set[str]] = {
    "school": set(),
    "department": {"school"},
    "branch": {"school", "department"},
}
ORG_TYPES = tuple(ORG_PARENTS)
USERNAME_PATTERN = re.compile(r"^\S+$")


class SpecError(ValueError):
    """清单本身有问题；报错里给出具体条目，便于照着改。"""


@dataclass
class OrgSpec:
    key: str
    name: str
    org_type: str
    parent: str | None = None
    leader_name: str | None = None
    leader_title: str | None = None
    leader_phone: str | None = None


@dataclass
class AccountSpec:
    username: str
    name: str
    role: str
    org: str
    password: str


@dataclass
class Spec:
    school: dict[str, Any]
    orgs: list[OrgSpec]
    accounts: list[AccountSpec]
    platform_tenant_id: str | None = None
    warnings: list[str] = field(default_factory=list)


def _text(value: Any, limit: int, label: str) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) > limit:
        raise SpecError(f"{label} 超过 {limit} 字：{text[:20]}…")
    return text


def load_spec(path: Path) -> Spec:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SpecError(f"找不到清单文件：{path}") from None
    except json.JSONDecodeError as exc:
        raise SpecError(f"清单不是合法 JSON：{exc}") from None

    school_raw = raw.get("school") or {}
    school = {
        "name": _text(school_raw.get("name"), 100, "school.name"),
        "contact_name": _text(school_raw.get("contact_name"), 50, "school.contact_name"),
        "contact_phone": _text(school_raw.get("contact_phone"), 20, "school.contact_phone"),
        "contact_email": _text(school_raw.get("contact_email"), 100, "school.contact_email"),
        "remark": _text(school_raw.get("remark"), 500, "school.remark"),
    }
    if not school["name"]:
        raise SpecError("school.name 不能为空：写学校全称")

    orgs: list[OrgSpec] = []
    keys: set[str] = set()
    for position, item in enumerate(raw.get("orgs") or [], start=1):
        key = _text(item.get("key"), 40, f"orgs[{position}].key")
        name = _text(item.get("name"), 100, f"orgs[{position}].name")
        org_type = _text(item.get("org_type") or item.get("type"), 20, f"orgs[{position}].type")
        if not key or not name or not org_type:
            raise SpecError(f"orgs[{position}] 需要 key、name、org_type 三个字段")
        if org_type not in ORG_TYPES:
            raise SpecError(f"orgs[{position}].org_type 只能是 {'/'.join(ORG_TYPES)}，收到 {org_type}")
        if key in keys:
            raise SpecError(f"orgs 里 key 重复：{key}")
        keys.add(key)
        orgs.append(
            OrgSpec(
                key=key,
                name=name,
                org_type=org_type,
                parent=_text(item.get("parent"), 40, f"orgs[{position}].parent"),
                leader_name=_text(item.get("leader_name"), 50, f"orgs[{position}].leader_name"),
                leader_title=_text(item.get("leader_title"), 50, f"orgs[{position}].leader_title"),
                leader_phone=_text(item.get("leader_phone"), 20, f"orgs[{position}].leader_phone"),
            )
        )

    warnings: list[str] = []
    if not orgs:
        raise SpecError("orgs 不能为空：至少要有一个 school 根组织")
    roots = [org for org in orgs if org.org_type == "school"]
    if len(roots) != 1:
        raise SpecError(f"必须有且只有一个 org_type=school 的根组织，当前 {len(roots)} 个")
    if roots[0].parent:
        raise SpecError("学校根组织不能有 parent")
    by_key = {org.key: org for org in orgs}
    for org in orgs:
        if org.org_type == "school":
            continue
        parent = by_key.get(org.parent or "")
        if parent is None:
            raise SpecError(f"组织「{org.name}」的 parent 找不到：{org.parent}")
        if parent.org_type not in ORG_PARENTS[org.org_type]:
            raise SpecError(
                f"组织「{org.name}」({org.org_type}) 不能挂在 {parent.org_type} 下；"
                f"允许的父级类型：{'、'.join(sorted(ORG_PARENTS[org.org_type]))}"
            )
    if _has_cycle(orgs):
        raise SpecError("组织 parent 关系存在循环")

    accounts: list[AccountSpec] = []
    seen_usernames: set[str] = set()
    for position, item in enumerate(raw.get("accounts") or [], start=1):
        username = _text(item.get("username"), 50, f"accounts[{position}].username")
        name = _text(item.get("name"), 50, f"accounts[{position}].name")
        role = _text(item.get("role"), 30, f"accounts[{position}].role")
        org_key = _text(item.get("org"), 40, f"accounts[{position}].org")
        password = str(item.get("password") or "")
        if not username or not name or not role or not org_key:
            raise SpecError(f"accounts[{position}] 需要 username、name、role、org 四个字段")
        if not USERNAME_PATTERN.match(username):
            raise SpecError(f"accounts[{position}].username 不能含空格：{username}")
        if role not in ROLE_ORG_TYPES:
            raise SpecError(
                f"accounts[{position}].role 只能是 {'/'.join(sorted(ROLE_ORG_TYPES))}，收到 {role}"
            )
        if username in seen_usernames:
            raise SpecError(f"accounts 里登录账号重复：{username}")
        seen_usernames.add(username)
        if not 8 <= len(password) <= 72:
            raise SpecError(f"accounts[{position}] 口令须 8–72 位（{username}）")
        target = by_key.get(org_key)
        if target is None:
            raise SpecError(f"accounts[{position}].org 找不到对应组织：{org_key}")
        if target.org_type not in ROLE_ORG_TYPES[role]:
            hint = (
                "（院系层面的组织员请用 department_admin 角色）"
                if role == "organizer"
                else ""
            )
            raise SpecError(
                f"账号 {username} 的角色 {role} 只能挂 "
                f"{'/'.join(sorted(ROLE_ORG_TYPES[role]))} 组织，清单里是 {target.org_type}{hint}"
            )
        accounts.append(
            AccountSpec(username=username, name=name, role=role, org=org_key, password=password)
        )

    admins = [account for account in accounts if account.role == "school_admin"]
    if not admins:
        warnings.append("清单里没有 school_admin：开通后学校没人能自助办理，建议补一个校级管理员账号")
    elif len(admins) == 1:
        warnings.append("只有一个校级管理员：系统不允许自审，涉及审核的环节建议再配一个")

    return Spec(
        school=school,
        orgs=orgs,
        accounts=accounts,
        platform_tenant_id=_text(raw.get("platform_tenant_id"), 36, "platform_tenant_id"),
        warnings=warnings,
    )


def _has_cycle(orgs: list[OrgSpec]) -> bool:
    by_key = {org.key: org for org in orgs}
    for org in orgs:
        seen: set[str] = set()
        current = org
        while current.parent:
            if current.key in seen:
                return True
            seen.add(current.key)
            current = by_key[current.parent]
    return False


def _ordered(orgs: list[OrgSpec]) -> list[OrgSpec]:
    """按 parent 依赖输出建树顺序；父级一定排在子级之前。"""
    ordered: list[OrgSpec] = []
    remaining = list(orgs)
    placed: set[str] = set()
    while remaining:
        for org in list(remaining):
            if org.parent and org.parent not in placed:
                continue
            ordered.append(org)
            placed.add(org.key)
            remaining.remove(org)
    return ordered


def _print_plan(spec: Spec) -> None:
    print(f"学校：{spec.school['name']}")
    if spec.school.get("contact_name"):
        print(f"联系人：{spec.school['contact_name']}")
    print("\n组织（按建树顺序）：")
    for org in _ordered(spec.orgs):
        parent = org.parent or "—"
        leader = f"｜负责人 {org.leader_name}" if org.leader_name else ""
        print(f"  - {org.name}（{org.org_type}，parent={parent}）{leader}")
    if spec.accounts:
        print("\n账号：")
        for account in spec.accounts:
            print(f"  - {account.username}｜{account.name}｜{account.role}｜{account.org}")
    for warning in spec.warnings:
        print(f"\n[提示] {warning}")


class Client:
    """薄封装：统一拼 base、带 token、把非 2xx 转成可读异常。"""

    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.http = httpx.Client(timeout=60.0)

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc: object) -> None:
        self.http.close()

    def login(self, username: str, password: str) -> None:
        response = self.http.post(
            f"{self.base}/auth/login", json={"username": username, "password": password}
        )
        if response.status_code != 200:
            raise SystemExit(f"平台管理员登录失败 HTTP {response.status_code}：{_reason(response)}")
        token = response.json().get("data", {}).get("access_token")
        if not token:
            raise SystemExit("登录返回里没有 access_token")
        self.http.headers.update({"Authorization": f"Bearer {token}"})

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self.http.get(f"{self.base}{path}", params=params or {})
        if response.status_code != 200:
            raise SystemExit(f"GET {path} 失败 HTTP {response.status_code}：{_reason(response)}")
        return response.json().get("data") or {}

    def post(
        self, path: str, payload: dict[str, Any], params: dict[str, Any] | None = None
    ) -> tuple[int, dict[str, Any]]:
        response = self.http.post(f"{self.base}{path}", json=payload, params=params or {})
        body: dict[str, Any] = {}
        try:
            body = response.json().get("data") or {}
        except ValueError:
            body = {}
        return response.status_code, body


def _reason(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except ValueError:
        return response.text[:200]
    if isinstance(detail, dict):
        return str(detail.get("message") or detail)
    return str(detail or response.text[:200])


def resolve_platform_tenant(client: Client, explicit: str | None) -> str:
    items = client.get("/admin/tenants").get("items") or []
    if explicit:
        match = next((item for item in items if item.get("id") == explicit), None)
        if match is None:
            raise SystemExit(f"清单里的 platform_tenant_id 不在租户列表中：{explicit}")
        if match.get("tenant_type") != "platform":
            raise SystemExit(f"platform_tenant_id 不是平台租户：{match.get('name')}")
        return explicit
    roots = [item for item in items if item.get("tenant_type") == "platform"]
    if len(roots) != 1:
        raise SystemExit(
            "无法唯一定位平台租户，请在清单里补 platform_tenant_id（候选："
            + "、".join(f"{item.get('name')}={item.get('id')}" for item in roots)
            + "）"
        )
    return str(roots[0]["id"])


def ensure_tenant(client: Client, spec: Spec, platform_id: str) -> tuple[str, bool]:
    items = client.get("/admin/tenants").get("items") or []
    match = next((item for item in items if item.get("name") == spec.school["name"]), None)
    if match is not None:
        if match.get("tenant_type") != "school":
            raise SystemExit(f"同名租户已存在但不是学校类型：{spec.school['name']}")
        return str(match["id"]), False

    payload = {"tenant_type": "school", "parent_id": platform_id}
    payload.update({key: value for key, value in spec.school.items() if value is not None})
    status, data = client.post("/admin/tenants", payload)
    if status not in (200, 201):
        raise SystemExit(f"开通学校失败 HTTP {status}：{data or '见服务端日志'}")
    tenant_id = data.get("id") or data.get("tenant_id")
    if not tenant_id:
        raise SystemExit("开通学校返回里没有 tenant_id")
    return str(tenant_id), True


def ensure_orgs(client: Client, spec: Spec, tenant_id: str) -> dict[str, str]:
    params = {"tenant_id": tenant_id}
    existing = {
        item["name"]: item for item in (client.get("/admin/organizations", params).get("items") or [])
    }
    org_ids: dict[str, str] = {}
    pending = list(spec.orgs)
    # 按依赖顺序处理：父级先建成，子级才有 parent_id 可用。
    while pending:
        progressed = False
        for org in list(pending):
            if org.parent and org.parent not in org_ids:
                continue
            found = existing.get(org.name)
            if found is not None:
                if found.get("org_type") != org.org_type:
                    raise SystemExit(
                        f"组织「{org.name}」已存在但类型是 {found.get('org_type')}，"
                        f"清单要求 {org.org_type}；请改名或先在系统里核对"
                    )
                org_ids[org.key] = str(found["id"])
                print(f"[skip] 组织已存在：{org.name}")
                pending.remove(org)
                progressed = True
                continue
            payload: dict[str, Any] = {"name": org.name, "org_type": org.org_type}
            if org.parent:
                payload["parent_id"] = org_ids[org.parent]
            for key in ("leader_name", "leader_title", "leader_phone"):
                value = getattr(org, key)
                if value:
                    payload[key] = value
            status, data = client.post("/admin/organizations", payload, params)
            if status not in (200, 201):
                raise SystemExit(f"组织「{org.name}」创建失败 HTTP {status}：{data}")
            org_ids[org.key] = str(data.get("id"))
            print(f"[ok] 组织：{org.name}（{org.org_type}）-> {org_ids[org.key]}")
            pending.remove(org)
            progressed = True
        if not progressed:
            missing = "、".join(f"{org.name}→{org.parent}" for org in pending)
            raise SystemExit(f"组织 parent 关系无法满足：{missing}")
    return org_ids


def ensure_accounts(
    client: Client, spec: Spec, tenant_id: str, org_ids: dict[str, str]
) -> list[dict[str, str]]:
    params = {"tenant_id": tenant_id}
    created: list[dict[str, str]] = []
    for account in spec.accounts:
        payload = {
            "username": account.username,
            "name": account.name,
            "password": account.password,
            "role": account.role,
            "org_unit_id": org_ids[account.org],
        }
        status, data = client.post("/admin/users", payload, params)
        if status in (200, 201):
            print(f"[ok] 账号：{account.username}（{account.role}）")
            created.append(
                {
                    "username": account.username,
                    "name": account.name,
                    "role": account.role,
                    "org": account.org,
                }
            )
        elif status == 409:
            print(f"[skip] 账号已存在：{account.username}")
        else:
            raise SystemExit(f"账号 {account.username} 创建失败 HTTP {status}：{data}")
    return created


def main() -> int:
    parser = argparse.ArgumentParser(description="新学校开户：租户、组织树与账号（幂等）")
    parser.add_argument("--spec", required=True, help="开户清单 JSON")
    parser.add_argument("--base-url", default=None, help="默认 http://127.0.0.1:<PORT>/api/v1")
    parser.add_argument("--admin-username", default="admin")
    parser.add_argument(
        "--admin-password",
        default=os.environ.get("PARTY_ADMIN_PASSWORD"),
        help="平台管理员口令；默认读环境变量 PARTY_ADMIN_PASSWORD",
    )
    parser.add_argument("--dry-run", action="store_true", help="只校验清单并打印计划")
    parser.add_argument("--json-out", default=None, help="把结果（含组织 ID）写到指定文件")
    args = parser.parse_args()

    try:
        spec = load_spec(Path(args.spec))
    except SpecError as exc:
        print(f"[清单错误] {exc}")
        return 2

    _print_plan(spec)
    if args.dry_run:
        print("\n预检通过：清单可以执行（未写入任何数据）")
        return 0

    if not args.admin_password:
        print("缺少平台管理员口令：用 --admin-password 或环境变量 PARTY_ADMIN_PASSWORD 提供")
        return 2

    base = args.base_url
    if not base:
        sys.path.append(str(Path(__file__).resolve().parent.parent))
        from app.core.config import settings  # noqa: PLC0415

        base = f"http://127.0.0.1:{settings.PORT}/api/v1"

    with Client(base) as client:
        client.login(args.admin_username, args.admin_password)
        platform_id = resolve_platform_tenant(client, spec.platform_tenant_id)
        print(f"\n平台租户：{platform_id}")
        tenant_id, created_tenant = ensure_tenant(client, spec, platform_id)
        print(f"[{'ok' if created_tenant else 'skip'}] 学校租户：{spec.school['name']} -> {tenant_id}")
        org_ids = ensure_orgs(client, spec, tenant_id)
        accounts = ensure_accounts(client, spec, tenant_id, org_ids)

    summary = {
        "tenant_id": tenant_id,
        "school": spec.school["name"],
        "orgs": {org.name: org_ids.get(org.key) for org in spec.orgs},
        "accounts": accounts,
        "next": [
            "学校管理员在「组织与党员 → 组织结构与负责人」核对该树",
            "校级管理 → 学校业务参数：填年度/时限/材料要求，并确认电子记录效力",
            "组织与党员 → 党员档案与材料：导入积极分子与申请人名册",
            "校级管理 → 本校账号管理：为名册人员建号并关联档案",
        ],
    }
    print("\n" + json.dumps(summary, ensure_ascii=False, indent=2))
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\n结果已写入 {args.json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
