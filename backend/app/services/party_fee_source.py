"""党费外部数据源适配（二期）。

职责边界很窄：**只把对方系统的数据变成** :class:`FeeRow`。
人员匹配、一人一月一条、``created/updated`` 统计全部复用
:meth:`~app.services.party_fee_service.PartyFeeService.apply_rows`，
与 CSV/XLSX 导入完全同一套口径——两条入口不允许有两套规则。

三条设计约束：

1. **未配置就报错，不静默降级**。``PARTY_FEE_SOURCE_URL`` 为空时直接抛
   :class:`FeeSourceError`，而不是返回空列表。空列表会让人误以为
   “自动同步成功、这个月确实没人缴”，从而漏催缴。
2. **不做字段猜测**。对方字段名与标准字段的对应关系必须由
   ``PARTY_FEE_SOURCE_FIELDS`` 显式声明；没声明的字段按标准名取。
3. **只读，不写对方**。本模块不向外部系统回写任何数据。
"""

from __future__ import annotations

import logging
from typing import Any, Mapping, Sequence

import httpx

from app.core.config import get_settings
from app.services.party_fee_service import FeeRow

logger = logging.getLogger(__name__)

#: 标准字段。顺序即文档顺序，改这里要同步 ``docs/党费数据源对接说明.md``。
STANDARD_FIELDS: tuple[str, ...] = (
    "name",
    "org",
    "member_no",
    "period",
    "amount",
    "paid_at",
    "method",
    "note",
)

#: 标准字段的中文名，仅用于报错提示
FIELD_LABELS = {
    "name": "姓名",
    "org": "组织",
    "member_no": "学号工号",
    "period": "月份",
    "amount": "金额",
    "paid_at": "缴纳日期",
    "method": "方式",
    "note": "备注",
}


class FeeSourceError(ValueError):
    """外部数据源不可用（未配置、连不上、响应不是预期结构）。"""


def source_enabled() -> bool:
    """是否配置了外部数据源。页面据此决定要不要显示「从数据源同步」按钮。"""
    return bool((get_settings().PARTY_FEE_SOURCE_URL or "").strip())


def pick_array(payload: Any, path: str) -> list[Any]:
    """按点号路径取明细数组；根层直接是数组时 ``path`` 留空。"""
    node = payload
    for key in [part for part in (path or "").split(".") if part]:
        if not isinstance(node, Mapping) or key not in node:
            raise FeeSourceError(
                f"响应里找不到明细数组：路径 {path!r} 在 {key!r} 处断了。"
                "请核对 PARTY_FEE_SOURCE_ARRAY_PATH。"
            )
        node = node[key]
    if isinstance(node, Mapping) and isinstance(node.get("items"), list):
        # 常见包装：{"items": [...]}，容忍这一层
        node = node["items"]
    if not isinstance(node, (list, tuple)):
        raise FeeSourceError(
            f"路径 {path or '(根)'} 取到的不是数组，而是 {type(node).__name__}。"
        )
    return list(node)


def _text(value: Any) -> str:
    """明细值转字符串。数字转成不带千分位的原样文本，None 归一为空串。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def rows_from_items(
    items: Sequence[Any],
    mapping: Mapping[str, str] | None = None,
    *,
    period: str = "",
) -> list[FeeRow]:
    """把明细数组映射成 :class:`FeeRow`。

    ``mapping`` 是「标准字段 → 对方字段名」。未声明的标准字段按标准名取值，
    所以对方字段名与标准名一致时可以完全不配映射。

    ``row_no`` 用明细在数组里的序号（从 1 开始），失败原因能对回到对方数据。
    """
    field_map = {k: v for k, v in (mapping or {}).items() if k in STANDARD_FIELDS and v}
    unknown = [k for k in (mapping or {}) if k not in STANDARD_FIELDS]
    if unknown:
        raise FeeSourceError(
            "PARTY_FEE_SOURCE_FIELDS 里有无法识别的标准字段："
            + "、".join(unknown)
            + "。可用字段："
            + "、".join(STANDARD_FIELDS)
        )

    rows: list[FeeRow] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, Mapping):
            raise FeeSourceError(f"第 {index} 条明细不是对象，无法按字段取值。")
        values = {
            field: _text(item.get(field_map.get(field, field))) for field in STANDARD_FIELDS
        }
        # 对方没给月份时用请求的月份兜底：按月拉取的接口通常不回填月份
        if not values["period"]:
            values["period"] = period
        rows.append(FeeRow(row_no=index, **values))
    return rows


def _build_request(period: str) -> tuple[str, str, dict[str, str], dict[str, str]]:
    """组装请求。返回 (url, method, headers, params)。"""
    cfg = get_settings()
    url = (cfg.PARTY_FEE_SOURCE_URL or "").strip()
    if not url:
        raise FeeSourceError(
            "未配置党费数据源。请设置 PARTY_FEE_SOURCE_URL，"
            "或继续使用「导入清单」上传文件。"
        )
    if not url.lower().startswith(("http://", "https://")):
        raise FeeSourceError("PARTY_FEE_SOURCE_URL 必须是 http(s) 地址。")

    method = (cfg.PARTY_FEE_SOURCE_METHOD or "GET").strip().upper()
    if method not in {"GET", "POST"}:
        raise FeeSourceError("PARTY_FEE_SOURCE_METHOD 只支持 GET 或 POST。")

    headers = {"Accept": "application/json"}
    token = (cfg.PARTY_FEE_SOURCE_TOKEN or "").strip()
    if token:
        headers[(cfg.PARTY_FEE_SOURCE_TOKEN_HEADER or "Authorization").strip()] = token

    params: dict[str, str] = {}
    param_name = (cfg.PARTY_FEE_SOURCE_PERIOD_PARAM or "").strip()
    if param_name and period:
        params[param_name] = period
    return url, method, headers, params


async def fetch_rows(period: str) -> list[FeeRow]:
    """从外部数据源拉取某个月的缴纳明细。

    失败一律抛 :class:`FeeSourceError`，调用方转成 4xx/5xx 给前端，
    不返回空列表（空列表与“真的没人缴”无法区分）。
    """
    cfg = get_settings()
    url, method, headers, params = _build_request(period)

    try:
        async with httpx.AsyncClient(timeout=cfg.PARTY_FEE_SOURCE_TIMEOUT) as client:
            if method == "GET":
                response = await client.get(url, headers=headers, params=params)
            else:
                # POST 把月份放 body，其余配置仍然走 query
                response = await client.post(url, headers=headers, json=params)
    except httpx.TimeoutException as exc:
        raise FeeSourceError(
            f"数据源请求超时（{cfg.PARTY_FEE_SOURCE_TIMEOUT} 秒）。请核对网络或稍后重试。"
        ) from exc
    except httpx.HTTPError as exc:
        raise FeeSourceError(f"数据源连接失败：{exc.__class__.__name__}") from exc

    if response.status_code >= 400:
        raise FeeSourceError(
            f"数据源返回 HTTP {response.status_code}。"
            "请核对地址、令牌与接口权限，不要用返回码当成“本月无数据”。"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise FeeSourceError("数据源返回的不是 JSON，无法解析。") from exc

    items = pick_array(payload, cfg.PARTY_FEE_SOURCE_ARRAY_PATH)
    if not items:
        # 这里的空是**接口明确返回了空数组**，与“拉不到”不同，可以如实告知
        logger.info("党费数据源 %s 在 %s 返回空明细", url, period or "未指定月份")
    return rows_from_items(items, cfg.PARTY_FEE_SOURCE_FIELDS, period=period)
