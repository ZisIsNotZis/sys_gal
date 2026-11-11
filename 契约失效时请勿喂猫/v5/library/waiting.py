"""Voluntary interruptible waiting; capability is scoped to one runner call."""
from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timedelta
import re

scheduler_enabled: ContextVar[bool] = ContextVar('interruptible_wait_scheduler', default=False)

PERCEPTION_WAIT = '有新动静'


def is_perception_wait(value: object) -> bool:
    """这是一种自主等候方式，不是可透露的排程时间，也不是睡眠。"""
    return isinstance(value, str) and value.strip() == PERCEPTION_WAIT


def wait_wake_on(args: dict) -> str:
    value = args.get('wake_on', 'any' if is_perception_wait(args.get('until')) else 'direct')
    if value not in ('any', 'direct'):
        raise ValueError('wake_on只接受any（所有实际动静）或direct（针对本人的动静）')
    return value


def parse_until(value: str, clock: int, date: str, *, allow_absolute: bool = False) -> int:
    """A relative +N minutes or a timezone-free local ISO date and minute."""
    if allow_absolute and type(value) is int:
        value = str(value)
    if not isinstance(value, str):
        raise ValueError('时刻必须是世界日期时间或 +分钟数' + ('或从开局日期零点起的绝对分钟数' if allow_absolute else ''))
    value = value.strip()
    if allow_absolute and re.fullmatch(r'[0-9]+', value):
        until = int(value)
    elif re.fullmatch(r'\+[0-9]+\s*(?:分钟)?', value):
        until = clock + int(re.fullmatch(r'\+([0-9]+)\s*(?:分钟)?', value).group(1))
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
