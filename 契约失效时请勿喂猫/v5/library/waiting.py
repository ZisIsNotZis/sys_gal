"""Voluntary interruptible waiting; capability is scoped to one runner call."""
from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timedelta
import re

scheduler_enabled: ContextVar[bool] = ContextVar('interruptible_wait_scheduler', default=False)


def parse_until(value: str, clock: int, date: str) -> int:
    """A relative +N minutes or a timezone-free local ISO date and minute."""
    if not isinstance(value, str):
        raise ValueError('等候时刻必须是世界日期时间或 +分钟数')
    value = value.strip()
    if re.fullmatch(r'\+[0-9]+', value):
        until = clock + int(value[1:])
    else:
        try:
            moment = datetime.fromisoformat(value)
            origin = datetime.fromisoformat(date + 'T00:00')
        except (ValueError, TypeError) as exc:
            raise ValueError('等候时刻请写 YYYY-MM-DD HH:MM 或 +分钟数') from exc
        if moment.tzinfo is not None or moment.second or moment.microsecond:
            raise ValueError('等候时刻只用世界本地日期和整分钟，不带时区')
        until = int((moment - origin).total_seconds() // 60)
    if until <= clock:
        raise ValueError('等候终点必须晚于此刻')
    if date:
        try:
            datetime.fromisoformat(date + 'T00:00') + timedelta(minutes=until)
        except (ValueError, OverflowError) as exc:
            raise ValueError('等候时刻超出了世界日期能够表示的范围') from exc
    return until
