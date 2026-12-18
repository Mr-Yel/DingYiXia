"""交易时段、节假日、状态文案与轮询节奏（不依赖 Qt / 网络）。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import Quote

CN_TZ = timezone(timedelta(hours=8))


def now_cn() -> datetime:
    """上海墙钟时间（naive）。不依赖 tzdata。"""
    return datetime.now(timezone.utc).astimezone(CN_TZ).replace(tzinfo=None)


def day_int(dt: datetime) -> int:
    return dt.year * 10000 + dt.month * 100 + dt.day


def hms(dt: datetime) -> int:
    return dt.hour * 10000 + dt.minute * 100 + dt.second


# 各年份法定休市日（月*100+日，区间含落在周末的日期，周末本身也不交易）。
# 2026：上交所 2026 年休市安排；2027：上交所 2027 年休市安排（国办发明电〔2026〕10 号）。
# 未收录的年份仅按周末判断，跨年时需补充。
_HOLIDAY_RANGES: dict[int, list[tuple[int, int]]] = {
    2026: [(101, 103), (215, 223), (404, 406), (501, 505), (619, 621), (925, 927), (1001, 1007)],
    2027: [(101, 103), (205, 213), (403, 405), (501, 505), (609, 609), (915, 915), (1001, 1007)],
}

HOLIDAYS: dict[int, set[int]] = {
    year: {md for lo, hi in ranges for md in range(lo, hi + 1)}
    for year, ranges in _HOLIDAY_RANGES.items()
}


def trading_date(dt: datetime) -> bool:
    if dt.weekday() >= 5:
        return False
    table = HOLIDAYS.get(dt.year)
    return True if table is None else dt.month * 100 + dt.day not in table


def session(dt: datetime) -> bool:
    """连续竞价时段。"""
    t = hms(dt)
    return 93000 <= t < 113000 or 130000 <= t < 145700


def expecting(dt: datetime) -> bool:
    """允许要求“新鲜报价”的时段（含集合竞价与收盘后缓冲）。"""
    t = hms(dt)
    return trading_date(dt) and (93000 <= t < 113010 or 130000 <= t < 150010)


def status_text(quote: Quote | None, failed: bool, now: datetime) -> str:
    if failed:
        return "连接异常"
    if quote is None:
        return "连接中"
    if expecting(now) and not quote.usable(now):
        return "行情过期"
    if day_int(quote.time) != day_int(now):
        return "历史报价"
    if quote.live(now):
        return "交易中"
    t = hms(now)
    if 113000 <= t < 130000:
        return "午休"
    if 145700 <= t < 150000:
        return "收盘竞价"
    return "已收盘" if t >= 150000 else "非连续交易"


def next_due(now: datetime, ok: bool) -> datetime:
    """下一次轮询时间：盘中 5 秒，收盘后 5 分钟，失败 30 秒，并对齐开收盘节点。"""
    if expecting(now):
        delay = 5
    elif not ok:
        delay = 30
    else:
        delay = 15 if 150000 < hms(now) < 150200 else 300
    nxt = now + timedelta(seconds=delay)
    if trading_date(now):
        for t in (93000, 130000, 150010):
            candidate = now.replace(hour=t // 10000, minute=t // 100 % 100,
                                    second=t % 100, microsecond=0)
            if now < candidate < nxt:
                nxt = candidate
    return nxt
