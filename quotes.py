"""腾讯行情接口的抓取与解析。"""
from __future__ import annotations

import urllib.request
from datetime import datetime
from decimal import Decimal

from core import Quote, Security, expecting, number


class QuoteError(Exception):
    """行情不可用。"""


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("gb18030", errors="replace")


def parse_tencent(text: str, s: Security) -> Quote:
    """解析 qt.gtimg.cn 的 `~` 分隔文本。字段顺序与原项目一致。"""
    prefix = "v_" + s.symbol + "="
    if not text.startswith(prefix):
        raise QuoteError("返回的证券代码与请求不一致。")
    body = text[len(prefix):].strip().strip('";')
    a = body.split("~")
    if len(a) <= 48 or a[2] != s.code:
        raise QuoteError("返回的证券代码与请求不一致。")

    name = a[1].strip()
    if not name or len(name) > 60:
        raise QuoteError("未取得有效报价，请核对代码或稍后重试。")

    try:
        t = datetime.strptime(a[30], "%Y%m%d%H%M%S")
    except ValueError:
        raise QuoteError("行情时间格式异常。") from None
    if t.strftime("%Y%m%d%H%M%S") != a[30]:
        raise QuoteError("行情时间格式异常。")

    last = number(a[3])
    if last is None or not 0 < last < 1000000:
        raise QuoteError("现价无效，未取得有效报价。")

    prev_close = number(a[4])
    prev_close = prev_close if prev_close is not None and prev_close > 0 else None
    open_ = number(a[5])
    open_ = open_ if open_ is not None and open_ > 0 else None

    high, low = number(a[33]), number(a[34])
    if high is not None and low is not None and 0 < low < high:
        if not low <= last <= high:
            raise QuoteError("现价不在今日高低区间内，报价异常。")
    else:
        high = low = None

    upper, lower = number(a[47]), number(a[48])
    if upper is not None and lower is not None and 0 < lower < upper:
        if not lower <= last <= upper:
            raise QuoteError("现价不在涨跌停区间内，报价异常。")
    else:
        upper = lower = None

    # 买一~买五（单位：手，1 手 = 100 股/份）。卖盘在 19~28，未使用。
    bids: list[tuple[Decimal, int]] = []
    cap = upper if upper is not None else Decimal(1000000)
    floor = lower if lower is not None else Decimal(0)
    for i in (9, 11, 13, 15, 17):
        price, vol = number(a[i]), number(a[i + 1])
        if price is None or price <= 0 or vol is None or vol <= 0:
            break
        if price < floor or price > cap or price > (bids[-1][0] if bids else cap):
            break
        qty = int(vol) * 100
        if qty <= 0 or qty > 10**12:
            break
        bids.append((price, qty))
        cap = price

    return Quote(
        security=s, name=name, time=t, last=last, prev_close=prev_close,
        open=open_, high=high, low=low, upper=upper, lower=lower,
        bids=tuple(bids), source="腾讯行情",
    )


def fetch_quote(s: Security, timeout: float = 4.0) -> Quote:
    url = "https://qt.gtimg.cn/q=" + s.symbol
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Peek-Python)",
        "Cache-Control": "no-cache",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                raise QuoteError(f"行情接口返回 HTTP {resp.status}")
            data = resp.read()
    except QuoteError:
        raise
    except Exception as exc:  # 网络异常统一转成 QuoteError
        raise QuoteError(f"连接失败：{exc}") from None
    if not data:
        raise QuoteError("行情接口返回空内容。")
    return parse_tencent(_decode(data), s)


def usable(quote: Quote, prev: Quote | None, now: datetime) -> bool:
    """时间单调不回退；盘中要求 15 秒内；拒绝未来时间。"""
    if prev is not None and prev.security == quote.security and quote.time < prev.time:
        return False
    age = (now - quote.time).total_seconds()
    if age < -3:
        return False
    if expecting(now) and age > 15:
        return False
    return True
