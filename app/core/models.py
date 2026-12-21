"""数值、证券、费用、持仓与行情的数据模型（不依赖 Qt / 网络）。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from .market import day_int, expecting, session, trading_date


class Problem(Exception):
    """给用户看的校验错误。"""


_NUM_RE = re.compile(r"^[0-9]+([.][0-9]{1,8})?$")
_INT_RE = re.compile(r"^[0-9]+$")


def number(s: object) -> Decimal | None:
    if not isinstance(s, str) or len(s) > 16 or not _NUM_RE.match(s):
        return None
    return Decimal(s)


def cents(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def show(n: Decimal, digits: int = 2, signed: bool = False) -> str:
    q = n.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    text = f"{q:,.{digits}f}"
    return ("+" if signed and n > 0 else "") + text


def raw(value: Decimal | None) -> str:
    """数字转无多余零的字符串（对应原版 Raw）。"""
    if value is None:
        return ""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


_FUTURE_RE = re.compile(r"^(IF|IH|IC|IM)\d{4}$")


@dataclass(frozen=True)
class Security:
    code: str
    exchange: str  # SH / SZ / BJ / CFFEX
    fund: bool
    future: bool = False

    @property
    def id(self) -> str:
        return f"{self.code}.{self.exchange}"

    @property
    def symbol(self) -> str:
        if self.future:
            return "nf_" + self.code
        return self.exchange.lower() + self.code

    @property
    def digits(self) -> int:
        if self.future:
            return 1
        return 3 if self.fund else 2

    @property
    def unit(self) -> str:
        if self.future:
            return "手"
        return "份" if self.fund else "股"

    @classmethod
    def parse(cls, raw_text: object) -> "Security | None":
        if not isinstance(raw_text, str):
            return None
        s = raw_text.strip().upper()
        fut = s.removeprefix("NF_")
        if fut.endswith(".CFFEX"):
            fut = fut[:-6]
        if _FUTURE_RE.match(fut) and 1 <= int(fut[-2:]) <= 12:
            return cls(fut, "CFFEX", False, True)
        code = "".join(ch for ch in s if ch.isascii() and ch.isdigit())
        if len(code) != 6:
            return None
        p3, p2 = code[:3], code[:2]
        if p3 in {"600", "601", "603", "605", "688", "689"}:
            ex, fund = "SH", False
        elif p3 in {"000", "001", "002", "003", "300", "301", "302"}:
            ex, fund = "SZ", False
        elif p3 == "920" or p2 in {"43", "83", "87"}:
            ex, fund = "BJ", False
        elif p3 == "159":
            ex, fund = "SZ", True
        elif p2 in {"51", "52", "56", "58"}:
            ex, fund = "SH", True
        else:
            return None
        if s not in (code, ex + code, code + "." + ex, ex + "." + code):
            return None
        return cls(code, ex, fund)


@dataclass(frozen=True)
class Fees:
    per_wan: Decimal | None
    minimum: Decimal
    stock: bool = False

    def charge(self, gross: Decimal, selling: bool = False) -> Decimal:
        if gross <= 0:
            return Decimal("0.00")
        commission = cents(max(self.minimum, gross * (self.per_wan or Decimal(0)) / Decimal(10000)))
        if not self.stock:
            return commission
        transfer = cents(gross / Decimal(100000))          # 0.01‰ 双向
        stamp = cents(gross / Decimal(2000)) if selling else Decimal("0.00")  # 0.5‰ 卖出
        return commission + transfer + stamp


@dataclass(frozen=True)
class Lot:
    date: int            # yyyymmdd
    shares: int
    price: Decimal
    gross: Decimal
    actual_fee: Decimal | None
    buy_fee: Decimal | None

    @property
    def entry(self) -> str:
        line = f"{self.date} {self.price} {self.shares}"
        if self.actual_fee is not None:
            line += f" {self.actual_fee}"
        return line


@dataclass
class Settings:
    entries: str = ""
    rate: str = ""
    minimum: str = ""
    same_day: bool | None = None

    def changing(self, lots: list[Lot], index: int | None, entry: str | None) -> "Settings":
        lines = [l.entry for l in lots]
        if index is not None:
            if not 0 <= index < len(lines):
                raise Problem("记录已变动，请重新打开。")
            if entry is not None:
                lines[index] = entry
            else:
                del lines[index]
        elif entry is not None:
            lines.append(entry)
        nxt = Settings(self.entries, self.rate, self.minimum, self.same_day)
        nxt.entries = "\n".join(lines)
        return nxt

    def parse(self, now: datetime, security: Security) -> tuple[list[Lot], Fees]:
        r = number(self.rate)
        m = number(self.minimum if self.minimum else "5")
        if not (self.rate == "" or (r is not None and r <= 30)):
            raise Problem("请核对每万元费率和单笔费用，金额精确到分。")
        if m is None or m > 1000 or cents(m) != m:
            raise Problem("请核对每万元费率和单笔费用，金额精确到分。")
        fees = Fees(r, m, stock=not security.fund)
        lines = self.entries.splitlines()
        if len(lines) > 5000:
            raise Problem("最多支持 5000 笔持仓。")
        lots: list[Lot] = []
        for i, line in enumerate(lines):
            parts = [p for p in re.split(r"[\s,，]+", line.strip()) if p]
            if not parts:
                continue
            failure = Problem(f"第 {i + 1} 行请核对日期、成交价、剩余数量和买入费用。")
            ds = parts[0].replace("-", "")
            if not 3 <= len(parts) <= 4 or len(ds) != 8:
                raise failure
            try:
                d = datetime.strptime(ds, "%Y%m%d")
            except ValueError:
                raise failure from None
            if d.strftime("%Y%m%d") != ds or day_int(d) > day_int(now) or not trading_date(d):
                raise failure
            price = number(parts[1])
            if price is None or not Decimal(0) < price <= Decimal(10000):
                raise failure
            if not _INT_RE.match(parts[2]):
                raise failure
            qty = int(parts[2])
            if not 1 <= qty <= 1000000000:
                raise failure
            gross = cents(price * Decimal(qty))
            if gross <= 0:
                raise failure
            actual: Decimal | None = None
            if len(parts) == 4:
                actual = number(parts[3])
                if actual is None or cents(actual) != actual:
                    raise failure
            lots.append(Lot(day_int(d), qty, price, gross, actual, actual if actual is not None else fees.charge(gross)))
        return lots, fees


@dataclass(frozen=True)
class Quote:
    security: Security
    name: str
    time: datetime
    last: Decimal
    prev_close: Decimal | None
    open: Decimal | None
    high: Decimal | None
    low: Decimal | None
    upper: Decimal | None   # 涨停价
    lower: Decimal | None   # 跌停价
    bids: tuple[tuple[Decimal, int], ...]
    source: str = "腾讯行情"

    def usable(self, now: datetime) -> bool:
        age = (now - self.time).total_seconds()
        return age >= -3 and (not expecting(now) or age <= 15)

    def live(self, now: datetime) -> bool:
        age = (now - self.time).total_seconds()
        return (
            trading_date(now) and day_int(now) == day_int(self.time)
            and session(now) and session(self.time) and -3 <= age <= 15
        )

    def proceeds(self, shares: int) -> Decimal | None:
        """按五档买盘逐档吃量估算卖出所得；盘口不够时返回 None。"""
        if shares <= 0:
            return None
        left, total = shares, Decimal(0)
        for price, qty in self.bids:
            take = min(left, qty)
            total += price * Decimal(take)
            left -= take
            if left == 0:
                return cents(total)
        return None


@dataclass(frozen=True)
class ResultPNL:
    gross: Decimal
    cost: Decimal
    fee: Decimal

    @property
    def net(self) -> Decimal:
        return self.gross - self.fee

    @property
    def profit(self) -> Decimal:
        return self.net - self.cost

    @property
    def percent(self) -> Decimal:
        return self.profit * 100 / self.cost


@dataclass(frozen=True)
class Estimate:
    available: Decimal
    locked: Decimal
    profit: Decimal | None
    percent: Decimal | None
    from_book: bool


@dataclass
class Position:
    lots: list[Lot]
    same_day: bool = False

    @property
    def shares(self) -> int:
        return sum(l.shares for l in self.lots)

    @property
    def gross_cost(self) -> Decimal:
        return sum((l.gross for l in self.lots), Decimal(0))

    @property
    def cost(self) -> Decimal | None:
        if any(l.buy_fee is None for l in self.lots):
            return None
        return self.gross_cost + sum((l.buy_fee for l in self.lots), Decimal(0))

    def eligible(self, on: int) -> "Position":
        return Position([l for l in self.lots if l.date < on or (self.same_day and l.date == on)], self.same_day)

    def amounts(self, quote: Quote) -> tuple[Decimal, Decimal] | None:
        date = day_int(quote.time)
        if self.shares <= 0 or any(l.date > date for l in self.lots):
            return None
        unlocked = self.eligible(date).shares
        return cents(quote.last * unlocked), cents(quote.last * (self.shares - unlocked))

    def sale(self, gross: Decimal, fees: Fees) -> ResultPNL | None:
        if self.shares <= 0:
            return None
        c = self.cost
        if c is None or c <= 0 or gross <= 0:
            return None
        return ResultPNL(cents(gross), c, fees.charge(cents(gross), selling=True))

    def average(self) -> Decimal | None:
        """含费成本价：(总成本或总买入额) / 总份额。"""
        if self.shares <= 0:
            return None
        total = self.cost if self.cost is not None else self.gross_cost
        return total / Decimal(self.shares)

    def evaluate(self, quote: Quote, fees: Fees, now: datetime) -> "Estimate | None":
        """对应原版 Position.Evaluate：可卖部分按买盘优先/最新价估算净盈亏。"""
        date = day_int(quote.time)
        if not self.lots or any(l.date > date for l in self.lots):
            return None
        sellable = [l for l in self.lots if self.same_day or l.date < date]
        qty = sum(l.shares for l in sellable)
        available = cents(quote.last * Decimal(qty))
        locked = cents(quote.last * Decimal(self.shares - qty))
        book = quote.proceeds(qty) if quote.live(now) else None
        gross = book if book is not None else available
        if qty == 0 or gross <= 0:
            return Estimate(available, locked, None, None, False)
        cost = sum((l.gross + (l.buy_fee if l.buy_fee is not None else fees.charge(l.gross))
                    for l in sellable), Decimal(0))
        profit = gross - fees.charge(gross, selling=True) - cost
        percent = profit * 100 / cost if cost > 0 else None
        return Estimate(available, locked, profit, percent, book is not None)
