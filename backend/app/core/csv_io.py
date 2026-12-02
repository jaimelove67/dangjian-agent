"""CSV 输出工具（各模块导出共用）。

两件事必须统一，否则每个导出处各写一遍、各修一遍：

- **UTF-8 BOM**：Excel 直接双击打开中文 CSV 不乱码；
- **危险首字符转文本**：以 ``= + - @`` 或制表 / 换行开头的单元格会被 Excel 当公式或换行
  处理，可能造成公式注入——统一加前导撇号转成文本。

只负责"行数据 → CSV 字节"，不含文件名、筛选口径与审计留痕（那些由调用方决定）。
"""

from __future__ import annotations

import csv
import io
from typing import Any, Iterable, Sequence


def _text(value: Any) -> str:
    """单元格转文本，并对危险首字符加前导撇号，避免 Excel 当公式执行。"""
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


def csv_bytes(headers: Sequence[str], rows: Iterable[Sequence[Any]]) -> bytes:
    """构造 UTF-8 BOM 的 CSV：Excel 可直接打开，危险首字符按文本处理。"""
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([_text(item) for item in headers])
    for row in rows:
        writer.writerow([_text(value) for value in row])
    return output.getvalue().encode("utf-8-sig")


def csv_document(
    meta: Sequence[Sequence[Any]],
    headers: Sequence[str],
    rows: Iterable[Sequence[Any]],
) -> bytes:
    """带抬头信息的 CSV：台账、汇总表这类需要"这份表是哪场活动"的导出用。

    抬头与表格同属一份 CSV，BOM 只能加一次，因此不能再调 ``csv_bytes`` 拼接——
    那样第二段的中文会乱码。表格与抬头共用同一套转义规则。
    """
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    for line in meta:
        writer.writerow([_text(item) for item in line])
    if meta:
        writer.writerow([])
    writer.writerow([_text(item) for item in headers])
    for row in rows:
        writer.writerow([_text(value) for value in row])
    return output.getvalue().encode("utf-8-sig")

