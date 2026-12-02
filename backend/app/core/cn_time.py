"""北京时间与 UTC 落库的统一口径。

容器默认 UTC，直接用 ``datetime.now()`` 会让落库时间比北京时间少 8 小时。所有需要
"现在"的字段一律用 :func:`now_utc` 取 UTC 无时区时间入库，输出给用户时用
:func:`iso_cn` 转北京时间，本地与容器行为一致。

单独成模块，是因为签到、台账、出勤统计三处都要用；分散定义必然漂移。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

CN_TZ = timezone(timedelta(hours=8))


def now_utc() -> datetime:
    """当前 UTC 时间，去掉时区信息后入库（项目内统一存 naive UTC）。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso_cn(value: datetime | None) -> str | None:
    """把落库的 naive UTC 转成带 +08:00 的北京时间字符串。"""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc).astimezone(CN_TZ).isoformat()
