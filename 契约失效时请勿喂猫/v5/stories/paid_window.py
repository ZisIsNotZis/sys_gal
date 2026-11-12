"""User-authorized DeepSeek windows, in Beijing time, checked at each request.

2026 holiday source (State Council notice, official government republication):
https://www.beijing.gov.cn/fuwu/bmfw/sy/jrts/202511/t20251104_4258838.html
Unknown years conservatively keep weekday peaks; do not guess holiday dates.
"""
from datetime import datetime, timedelta, timezone

from engine.agent import ProviderPaused


BEIJING = timezone(timedelta(hours=8))
HOLIDAYS_2026 = ((1, 1, 3), (2, 15, 23), (4, 4, 6), (5, 1, 5),
                 (6, 19, 21), (9, 25, 27), (10, 1, 7))
SAFETY_SECONDS = 120


def require_off_peak(now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError('paid-window clock must have an explicit timezone')
    local = now.astimezone(BEIJING)
    holiday = local.year == 2026 and any(
        local.month == month and start <= local.day <= end
        for month, start, end in HOLIDAYS_2026)
    # The user's price rule explicitly includes all weekends, even makeup days.
    if local.weekday() >= 5 or holiday:
        return
    for begin, end in ((9, 12), (14, 18)):
        boundary = local.replace(hour=begin, minute=0, second=0, microsecond=0)
        resume = local.replace(hour=end, minute=0, second=0, microsecond=0)
        if boundary - timedelta(seconds=SAFETY_SECONDS) <= local < resume:
            raise ProviderPaused(
                '按用户费用约束暂停新增付费请求；高峰前预留两分钟，保留原检查点等待空闲时段',
                resume.isoformat())
