"""学校《培养考察登记表》栏目映射：校验、读取、保存与导出。

设计取舍见 ``app/models/development_form.py``：映射是**数据**，不是代码。这里只负责
把学校管理员填的"栏目 → 目录编号"整理干净，并算出覆盖率；不推断栏目、不代填表格。

校验原则（宁可报错也不静默丢数据）：

- 栏目名必填、限长，空栏目整条丢弃没有意义，所以直接报错；
- 关联的目录编号必须真实存在（``m01``..``m38``），写错一个编号等于让一项材料永远
  显示"未映射"，因此直接报错并指出是哪个编号；
- 编号可以去重、可以跨栏目复用（一份材料支撑多栏），但同一栏目内不允许重复；
- 单校栏目数上限 60，超过基本是把整张表连说明文字一起粘进来了，提示拆成多栏。

覆盖率按**去重后的目录项**计算：38 项里有多少项至少落到一个栏目。栏目多寡不影响覆盖率，
否则学校把一栏拆成三栏就会"看起来更完整"。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.development_form import DevelopmentFormMapping
from app.rules.archive_checklist import (
    ARCHIVE_CHECKLIST,
    SECTION_LABELS,
    SECTION_ORDER,
)

#: 目录编号索引：只按 code 查，名称有重名
ITEM_INDEX = {item.code: item for item in ARCHIVE_CHECKLIST}
ITEM_CODES = tuple(ITEM_INDEX)

MAX_COLUMNS = 60
MAX_LABEL = 100
MAX_NOTE = 500
MAX_FORM_NAME = 200


class MappingValidationError(ValueError):
    """映射内容不合法；消息直接展示给填写人。"""


class MappingConflict(RuntimeError):
    """并发保存：库里的 revision 已不是客户端拿到的那个。"""

    def __init__(self, current_revision: int) -> None:
        super().__init__(f"映射已被他人修改（当前版本 {current_revision}），请刷新后重试")
        self.current_revision = current_revision


def _clean_text(value: Any, *, limit: int, field: str) -> str:
    text = str(value or "").strip()
    if len(text) > limit:
        raise MappingValidationError(f"{field}过长（上限 {limit} 字）")
    return text


def normalize_columns(raw: Any) -> list[dict[str, Any]]:
    """把前端提交的栏目整理成可入库结构；不合法就抛错，不做"尽量保存"。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise MappingValidationError("columns 必须是数组")
    if len(raw) > MAX_COLUMNS:
        raise MappingValidationError(f"栏目过多（{len(raw)} 栏，上限 {MAX_COLUMNS} 栏）")

    cleaned: list[dict[str, Any]] = []
    seen_labels: set[str] = set()
    for index, entry in enumerate(raw, start=1):
        if not isinstance(entry, dict):
            raise MappingValidationError(f"第 {index} 栏格式不正确")
        label = _clean_text(entry.get("label"), limit=MAX_LABEL, field=f"第 {index} 栏名称")
        if not label:
            raise MappingValidationError(f"第 {index} 栏缺少栏目名称")
        if label in seen_labels:
            raise MappingValidationError(f"栏目名称重复：{label}")
        seen_labels.add(label)

        codes_raw = entry.get("codes") or []
        if not isinstance(codes_raw, list):
            raise MappingValidationError(f"第 {index} 栏关联材料必须是数组")
        codes: list[str] = []
        for code in codes_raw:
            normalized = str(code or "").strip().lower()
            if not normalized:
                continue
            if normalized not in ITEM_INDEX:
                raise MappingValidationError(f"第 {index} 栏引用了不存在的材料编号：{code}")
            if normalized in codes:
                continue
            codes.append(normalized)
        # 栏目允许暂时不挂材料（学校先按表头把栏目铺出来），覆盖率会体现为未映射
        cleaned.append(
            {
                "id": _clean_text(entry.get("id"), limit=20, field=f"第 {index} 栏 id") or f"c{index}",
                "label": label,
                "codes": codes,
                "note": _clean_text(entry.get("note"), limit=MAX_NOTE, field=f"第 {index} 栏说明"),
            }
        )
    return cleaned


def coverage(columns: list[dict[str, Any]]) -> dict[str, Any]:
    """按去重目录项算覆盖率。"""
    mapped: set[str] = set()
    for column in columns:
        mapped.update(column.get("codes") or [])
    missing = [code for code in ITEM_CODES if code not in mapped]
    return {
        "total": len(ITEM_CODES),
        "mapped": len(ITEM_CODES) - len(missing),
        "missing_codes": missing,
        "percent": round((len(ITEM_CODES) - len(missing)) * 100 / len(ITEM_CODES)),
    }


def build_payload(row: DevelopmentFormMapping | None) -> dict[str, Any]:
    """返回给前端的完整视图：表头信息 + 栏目 + 38 项各自的归属栏目。"""
    columns = list((row.columns if row else []) or [])
    column_by_code: dict[str, list[str]] = {code: [] for code in ITEM_CODES}
    for column in columns:
        for code in column.get("codes") or []:
            column_by_code.setdefault(code, []).append(column.get("label", ""))

    items = [
        {
            "code": item.code,
            "no": item.no,
            "name": item.name,
            "section": item.section,
            "section_label": SECTION_LABELS.get(item.section, ""),
            "required": item.required,
            "column_labels": column_by_code.get(item.code, []),
        }
        for item in ARCHIVE_CHECKLIST
    ]
    return {
        "configured": bool(row is not None and columns),
        "form_name": row.form_name if row else "",
        "form_issuer": row.form_issuer if row else "",
        "note": row.note if row else "",
        "revision": row.revision if row else 0,
        "columns": columns,
        "items": items,
        "sections": [
            {"key": section, "label": SECTION_LABELS[section]}
            for section in SECTION_ORDER
        ],
        "coverage": coverage(columns),
    }


async def get_mapping(session: AsyncSession, tenant_id: str) -> DevelopmentFormMapping | None:
    result = await session.execute(
        select(DevelopmentFormMapping).where(
            DevelopmentFormMapping.tenant_id == tenant_id,
            DevelopmentFormMapping.is_deleted.is_(False),
        )
    )
    return result.scalars().first()


async def load_payload(session: AsyncSession, tenant_id: str) -> dict[str, Any]:
    return build_payload(await get_mapping(session, tenant_id))


def check_revision(current: int, expected: int | None) -> None:
    """并发保护：客户端必须带上自己看到的 revision，首次创建传 0。"""
    if expected is None:
        raise MappingValidationError("缺少 expected_revision，请刷新后重试")
    if int(expected) != current:
        raise MappingConflict(current)


async def save_mapping(
    session: AsyncSession,
    *,
    tenant_id: str,
    actor_id: str,
    form_name: Any,
    form_issuer: Any,
    note: Any,
    columns: Any,
    expected_revision: int | None,
) -> dict[str, Any]:
    """保存映射。``expected_revision`` 为 0 表示"首次创建"，纳秒级并发也能挡住。"""
    row = await get_mapping(session, tenant_id)
    current = row.revision if row else 0
    check_revision(current, expected_revision)

    cleaned = normalize_columns(columns)
    if row is None:
        if int(expected_revision) != 0:
            raise MappingConflict(0)
        row = DevelopmentFormMapping(tenant_id=tenant_id, revision=1)
        session.add(row)
    else:
        row.revision = current + 1

    row.form_name = _clean_text(form_name, limit=MAX_FORM_NAME, field="表格名称")
    row.form_issuer = _clean_text(form_issuer, limit=MAX_FORM_NAME, field="发文单位/文号")
    row.note = _clean_text(note, limit=MAX_NOTE, field="说明")
    row.columns = cleaned
    row.updated_by = actor_id
    await session.flush()
    await session.commit()
    return build_payload(row)


CSV_HEADER = (
    "序号",
    "材料编号",
    "材料名称",
    "所属阶段",
    "是否必备",
    "学校登记表栏目",
    "标注",
)


def to_csv(payload: dict[str, Any]) -> bytes:
    """导出对照表：一行一项材料，栏目留空即为学校尚未映射。"""
    from app.core.csv_io import csv_document

    rows: list[list[Any]] = []
    for item in payload["items"]:
        rows.append(
            [
                item["no"],
                item["code"],
                item["name"],
                item["section_label"],
                "必备" if item["required"] else "按需",
                " / ".join(item.get("column_labels") or []),
                "" if item.get("column_labels") else "未映射",
            ]
        )
    title = payload.get("form_name") or "学校培养考察登记表"
    meta = [
        [f"表名：{title}"],
        [f"发文单位/文号：{payload.get('form_issuer') or '—'}"],
        [
            "已映射："
            f"{payload['coverage']['mapped']} / {payload['coverage']['total']} 项"
            "（按材料去重计算，栏目拆分不影响覆盖率）"
        ],
    ]
    return csv_document(meta, CSV_HEADER, rows)
