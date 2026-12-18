"""到价提醒规则。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .market import day_int, expecting, trading_date
from .models import Problem, Quote, Security, number, show


@dataclass
class AlertRule:
    high: Decimal | None = None
    low: Decimal | None = None

    @property
    def active(self) -> bool:
        return self.high is not None or self.low is not None

    @classmethod
    def parse(cls, high_raw: str, low_raw: str, security: Security) -> "AlertRule":
        def price(text_raw: str) -> Decimal | None:
            text = text_raw.strip()
            if not text:
                return None
            p = number(text)
            frac = text.split(".")[1] if "." in text else ""
            if p is None or p <= 0 or p >= Decimal(1000000) or len(frac) > security.digits:
                raise Problem(f"请输入正数，最多保留 {security.digits} 位小数。")
            return p

        rule = cls(price(high_raw), price(low_raw))
        if rule.high is not None and rule.low is not None and rule.low >= rule.high:
            raise Problem("下限必须低于上限。")
        return rule

    def check(self, quote: Quote, security: Security, now: datetime) -> str | None:
        """命中则消耗该侧阈值并返回提示文案。"""
        age = (now - quote.time).total_seconds()
        if (
            not self.active or quote.security != security
            or day_int(quote.time) != day_int(now) or not trading_date(now)
            or age < -3 or age > 15 or not expecting(now) or not expecting(quote.time)
        ):
            return None
        if self.high is not None and quote.last >= self.high:
            hit = self.high
            self.high = None
            return f"达到上限 {show(hit, security.digits)}"
        if self.low is not None and quote.last <= self.low:
            hit = self.low
            self.low = None
            return f"达到下限 {show(hit, security.digits)}"
        return None
