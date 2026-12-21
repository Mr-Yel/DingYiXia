"""离线回归测试：python tests.py"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import app.core as core
from app.core import AlertRule, Fees, Position, Problem, Security, Settings, raw, show
from app.data import quotes, store

TENCENT_SAMPLE = (
    'v_sh600519="1~XD贵州茅~600519~1516.44~1486.40~1490.00~33470~18639~14831~0.00~0~0.00~0~0.00~0~0.00~0~0.00~0~'
    '1516.44~3~0.00~0~0.00~0~0.00~0~0.00~0~~20261218151853~30.04~2.02~1522.00~1486.60~1516.44/33470/5044425977~'
    '33470~504443~0.27~23.07~~1522.00~1486.60~2.38~18956.74~18956.74~7.92~1635.04~1337.76~1.01~-3~1507.15~22.05~23.03~~~'
    '-0.10~504442.5977~181.9728~12~   B~GP-A~14.57~0.00~3.54~30.29~26.74~1533.13~1125.41~1.95~3.86~22.16~1250081601~'
    '1250081601~-100.00~12.53~1250081601~~~12.05~-0.22~~CNY~0~__RD__F__N~0.00~0~";'
)


def _quote_for_test(last: str = "1.984", bids=((("1.983"), "6"), (("1.982"), "4")),
                    prev: str = "1.960", high: str = "2.020", low: str = "1.960",
                    upper: str = "2.150", lower: str = "1.770",
                    ts: str = "20261214103000", name: str = "科创信息ETF华安"):
    """基于真实响应模板构造 588260 的测试用报价字符串。"""
    text = (TENCENT_SAMPLE
            .replace("sh600519", "sh588260").replace("~600519~", "~588260~")
            .replace("~XD贵州茅~", f"~{name}~")
            .replace("~1516.44~", f"~{last}~", 1)
            .replace("~1486.40~", f"~{prev}~").replace("~1490.00~", "~1.965~")
            .replace("~1522.00~", f"~{high}~").replace("~1486.60~", f"~{low}~")
            .replace("~1635.04~", f"~{upper}~").replace("~1337.76~", f"~{lower}~")
            .replace("~20261218151853~", f"~{ts}~"))
    a = text.split("~")
    a[9:19] = [bids[0][0], bids[0][1], bids[1][0], bids[1][1], "0.00", "0", "0.00", "0", "0.00", "0"]
    return "~".join(a)


def test_security():
    s = Security.parse("600519")
    assert s == Security("600519", "SH", False)
    assert s.id == "600519.SH" and s.symbol == "sh600519" and s.digits == 2 and s.unit == "股"
    assert Security.parse("sh600519") == s
    assert Security.parse("600519.SH") == s
    assert Security.parse("SH.600519") == s
    assert Security.parse("600519.SZ") is None
    f = Security.parse("588260")
    assert f == Security("588260", "SH", True) and f.digits == 3 and f.unit == "份"
    assert Security.parse("159915") == Security("159915", "SZ", True)
    assert Security.parse("920001") == Security("920001", "BJ", False)
    for bj in ("430047", "830799", "870199", "920001"):
        assert Security.parse(bj).exchange == "BJ", bj
        assert Security.parse("bj" + bj).id == bj + ".BJ", bj
    assert Security.parse("899050") is None  # 北证指数，非个股
    for bad in ("700000", "60051", "abc600519", "", "6005191", "123456"):
        assert Security.parse(bad) is None, bad


def test_numbers():
    assert core.number("1.95") == Decimal("1.95")
    assert core.number("0") == Decimal("0")
    assert core.number("1.12345678") is not None
    assert core.number("1.123456789") is None
    assert core.number("1e5") is None
    assert core.number("-1") is None
    assert core.number("1" * 17) is None
    assert core.cents(Decimal("10.005")) == Decimal("10.01")
    assert show(Decimal("1234.5")) == "1,234.50"
    assert show(Decimal("1.5"), 2, signed=True) == "+1.50"
    assert show(Decimal("0"), 2, signed=True) == "0.00"
    assert show(Decimal("10.005"), 2) == "10.01"
    assert raw(Decimal("1.990")) == "1.99" and raw(Decimal("5.00")) == "5"
    assert raw(None) == "" and raw(Decimal("0.00")) == "0"


def test_fees():
    fund = Fees(Decimal("2.5"), Decimal("5"), stock=False)
    assert fund.charge(0) == 0
    assert fund.charge(Decimal(10)) == Decimal("5.00")
    assert fund.charge(Decimal(40020)) == Decimal("10.01")
    stock = Fees(Decimal("2.5"), Decimal("5"), stock=True)
    assert stock.charge(Decimal(40020)) == Decimal("10.41")           # 10.01 + 过户 0.40
    assert stock.charge(Decimal(40020), selling=True) == Decimal("30.42")  # + 印花 20.01


NOW = datetime(2026, 12, 14, 10, 30, 0)


def test_settings_and_position():
    s = Settings(entries="2026-12-11 1.950 1000 5.00\n2026-12-14 1.960 500", rate="2.5", minimum="5")
    lots, fees = s.parse(NOW, Security.parse("588260"))
    assert len(lots) == 2 and not fees.stock
    all_pos = Position(lots)
    assert all_pos.shares == 1500 and all_pos.gross_cost == Decimal("2930.00")
    eligible = all_pos.eligible(core.day_int(NOW))
    assert eligible.shares == 1000 and eligible.cost == Decimal("1955")
    assert all_pos.eligible(20261215).shares == 1500
    assert all_pos.eligible(20261211).shares == 0

    q = quotes.parse_tencent(_quote_for_test(), Security.parse("588260"))
    assert q.last == Decimal("1.984") and q.time == NOW
    split = all_pos.amounts(q)
    assert split == (Decimal("1984.00"), Decimal("992.00"))
    assert eligible.amounts(q) == (Decimal("1984.00"), Decimal("0.00"))
    assert Position([lots[1]]).amounts(q) == (Decimal("0.00"), Decimal("992.00"))
    assert Position([]).amounts(q) is None
    future = core.Lot(20261215, 100, Decimal("2"), Decimal("200"), None, Decimal("5"))
    assert Position([future]).amounts(q) is None
    assert q.live(NOW) and not q.live(datetime(2026, 12, 14, 10, 30, 16))

    q2 = quotes.parse_tencent(_with_live_fields(TENCENT_SAMPLE), Security.parse("600519"))
    assert q2.proceeds(400) == Decimal("606575.00") and q2.proceeds(401) is None

    sample = Settings(entries="2026-12-11 1.950 1000 5.00\n2026-12-14 1.960 500", rate="2.5", minimum="5")
    lots2, fees2 = sample.parse(NOW, Security.parse("588260"))
    pos2 = Position(lots2)
    assert pos2.eligible(20261214).sale(Decimal("1982.60"), fees2).net == Decimal("1977.60")
    assert pos2.eligible(20261214).sale(Decimal("1982.60"), fees2).profit == Decimal("22.60")
    assert pos2.eligible(20261214).sale(Decimal("1900"), fees2).profit == Decimal("-60.00")

    assert core.trading_date(datetime(2026, 10, 1)) is False
    assert core.trading_date(datetime(2026, 12, 12)) is False
    assert core.trading_date(datetime(2026, 12, 14)) is True
    assert core.trading_date(datetime(2027, 7, 1)) is True

    # 对应原版 Position.Evaluate：买盘优先、可卖份额计成本
    pos = Position(lots2, same_day=False)
    assert pos.average() == Decimal("1.96")           # 2940 / 1500
    ev = pos.evaluate(q, fees2, NOW)
    assert ev is not None and ev.from_book
    assert ev.available == Decimal("1984.00") and ev.locked == Decimal("992.00")
    assert ev.profit == Decimal("22.60")
    assert q.usable(NOW) and not q.usable(datetime(2026, 12, 14, 10, 30, 16))
    pos_same = Position(lots2, same_day=True)
    ev_same = pos_same.evaluate(q, fees2, NOW)
    assert ev_same.locked == Decimal("0.00") and ev_same.available == Decimal("2976.00")
    assert Position([future]).evaluate(q, fees2, NOW) is None
    assert Position([]).average() is None


def _with_live_fields(text: str) -> str:
    """把收盘后全为 0 的五档买盘换成测试用非零盘口。"""
    a = text.split("~")
    a[9:19] = ["1516.44", "3", "1516.43", "1", "0.00", "0", "0.00", "0", "0.00", "0"]
    return "~".join(a)


def test_changing_and_errors():
    now = NOW
    pending = Settings(entries="20261211 1.9 1000 4\n20261214 1.8 500", rate="2.5", minimum="5")
    partial = Position(pending.parse(now, Security.parse("588260"))[0])
    assert partial.cost == Decimal("2809") and partial.gross_cost == Decimal("2800")
    added = pending.changing(partial.lots, None, "20261214 1.980 100")
    new_lots = added.parse(now, Security.parse("588260"))[0]
    assert len(new_lots) == 3 and new_lots[0].actual_fee == Decimal("4") and new_lots[1].actual_fee is None
    edited = added.changing(new_lots, 2, "20261214 1.984 200")
    revised = edited.parse(now, Security.parse("588260"))[0]
    assert revised[2].gross == Decimal("396.80")
    removed = edited.changing(revised, 2, None)
    removed.minimum = "6"
    final_lots, final_fees = removed.parse(now, Security.parse("588260"))
    assert len(final_lots) == 2 and final_fees.minimum == Decimal("6")
    for bad in ("20261214 0 100", "20261214 1.9 0", "20261214 1.9 1.5", "20261314 1.9 100",
                "20261215 1.9 100", "20261214 1.9 100 1.001"):
        try:
            Settings(entries=bad, rate="2.5", minimum="5").parse(now, Security.parse("588260"))
            raise AssertionError("应当拒绝：" + bad)
        except Problem:
            pass
    try:
        Settings(rate="31").parse(now, Security.parse("588260"))
        raise AssertionError("费率上限 30")
    except Problem:
        pass


def test_tencent_parser():
    s = Security.parse("600519")
    q = quotes.parse_tencent(TENCENT_SAMPLE, s)
    assert q.name == "XD贵州茅" and q.last == Decimal("1516.44")
    assert q.prev_close == Decimal("1486.40") and q.open == Decimal("1490.00")
    assert q.high == Decimal("1522.00") and q.low == Decimal("1486.60")
    assert q.upper == Decimal("1635.04") and q.lower == Decimal("1337.76")
    assert q.time == datetime(2026, 12, 18, 15, 18, 53)
    assert q.bids == ()  # 收盘后盘口为空

    live = quotes.parse_tencent(_with_live_fields(TENCENT_SAMPLE), s)
    assert live.bids == ((Decimal("1516.44"), 300), (Decimal("1516.43"), 100))

    for bad in (
        TENCENT_SAMPLE.replace("v_sh600519=", "v_sz600519="),
        TENCENT_SAMPLE.replace("~600519~", "~600520~", 1),
        TENCENT_SAMPLE.replace("~1516.44~", "~9999.00~", 1),
        TENCENT_SAMPLE.replace("~20261218151853~", "~20261318151853~"),
        'v_sh600519="1~' + "x" * 80 + TENCENT_SAMPLE[40:],
    ):
        try:
            quotes.parse_tencent(bad, s)
            raise AssertionError("应当拒绝异常响应")
        except quotes.QuoteError:
            pass


SINA_FUTURES_SAMPLE = (
    'var hq_str_nf_IF2703="3921.000,3947.200,3912.200,3934.400,20368,80084039.400,'
    '140692.000,0.000,0.000,4289.400,3509.800,0.000,0.000,3913.200,3899.600,145979.000,'
    '3934.200,2,0.000,0,0.000,0,0.000,0,0.000,0,3934.600,1,0.000,0,0.000,0,0.000,0,'
    '0.000,0,2026-12-21,10:13:37,400,1,,,,,,,,,3931.856,沪深300指数期货2703";'
)


def test_futures_index():
    s = Security.parse("IF2703")
    assert s == Security("IF2703", "CFFEX", False, True)
    assert s.id == "IF2703.CFFEX" and s.symbol == "nf_IF2703"
    assert s.digits == 1 and s.unit == "手"
    assert Security.parse("if2703") == s
    assert Security.parse("IF2703.CFFEX") == s
    assert Security.parse("nf_IF2703") == s
    for kind in ("IH", "IC", "IM"):
        assert Security.parse(kind + "2703").future
    for bad in ("IF270", "IF2713", "IF27030", "IF0000", "ZZ2703", "IF2703.SH", "TS2703"):
        assert Security.parse(bad) is None, bad

    q = quotes.parse_sina_futures(SINA_FUTURES_SAMPLE, s)
    assert q.name == "沪深300指数期货2703"
    assert q.last == Decimal("3934.400")
    assert q.prev_close == Decimal("3899.600")  # 昨结算
    assert q.open == Decimal("3921.000") and q.high == Decimal("3947.200")
    assert q.low == Decimal("3912.200")
    assert q.upper == Decimal("4289.400") and q.lower == Decimal("3509.800")
    assert q.time == datetime(2026, 12, 21, 10, 13, 37)
    assert q.source == "新浪期货" and q.bids == ()
    live = datetime(2026, 12, 21, 10, 13, 42)
    assert q.usable(live) and quotes.usable(q, None, live)

    rule = AlertRule.parse("3934.0", "3900.0", s)
    assert rule.check(q, s, live) == "达到上限 3,934.0"
    try:
        AlertRule.parse("3935.05", "", s)
        raise AssertionError("期货价格最多 1 位小数")
    except Problem:
        pass

    for bad in (
        SINA_FUTURES_SAMPLE.replace("var hq_str_nf_IF2703=", "var hq_str_nf_IF2704="),
        SINA_FUTURES_SAMPLE.replace("3934.400", "9999.000", 1),  # 超出高低区间
        SINA_FUTURES_SAMPLE.replace("2026-12-21", "2026-13-21"),
        'var hq_str_nf_IF2703="";',
    ):
        try:
            quotes.parse_sina_futures(bad, s)
            raise AssertionError("应当拒绝异常期货响应")
        except quotes.QuoteError:
            pass

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "settings.json"
        prefs = store.default_prefs()
        prefs["watch"] = [s.id]
        prefs["current"] = s.id
        prefs["names"] = {s.id: q.name}
        prefs["alerts"] = {s.id: {"high": "3935"}}
        store.save_prefs(path, prefs)
        loaded = store.load_prefs(path, datetime(2026, 12, 21, 10, 13, 42))
        assert loaded["watch"] == [s.id] and loaded["current"] == s.id
        assert loaded["alerts"] == {s.id: {"high": "3935"}}


def test_usable_and_alerts():
    s = Security.parse("588260")
    q = quotes.parse_tencent(_quote_for_test(), s)
    assert quotes.usable(q, None, datetime(2026, 12, 14, 10, 30, 5))
    assert not quotes.usable(q, None, datetime(2026, 12, 14, 10, 30, 16))  # 盘中超过 15 秒
    assert quotes.usable(q, None, datetime(2026, 12, 14, 15, 40, 0))       # 收盘后允许旧快照
    assert not quotes.usable(q, None, datetime(2026, 12, 14, 10, 29, 50))  # 未来时间超过 3 秒
    newer = quotes.parse_tencent(_with_live_fields(TENCENT_SAMPLE), Security.parse("600519"))
    assert quotes.usable(q, newer, datetime(2026, 12, 14, 10, 30, 5)) is True  # 不同标的互不影响

    rule = AlertRule.parse("1.99", "1.97", s)
    assert rule.high == Decimal("1.99") and rule.low == Decimal("1.97")
    try:
        AlertRule.parse("1.97", "1.99", s)
        raise AssertionError("下限必须低于上限")
    except Problem:
        pass
    try:
        AlertRule.parse("1.9999", "", s)
        raise AssertionError("ETF 最多 3 位小数")
    except Problem:
        pass

    rule = AlertRule(high=Decimal("1.984"), low=None)
    hit = rule.check(q, s, datetime(2026, 12, 14, 10, 30, 5))
    assert hit == "达到上限 1.984", hit
    assert rule.high is None
    assert rule.check(q, s, datetime(2026, 12, 14, 10, 30, 6)) is None  # 只触发一次
    rule = AlertRule(high=None, low=Decimal("2"))
    assert rule.check(q, s, datetime(2026, 12, 14, 10, 30, 5)) == "达到下限 2.000"
    assert AlertRule(high=Decimal("2.5"), low=None).check(q, s, datetime(2026, 12, 14, 15, 30, 0)) is None


def test_backup_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        prefs = store.default_prefs()
        settings = Settings(entries="20261211 1.950 1000 5.00", rate="2.5", minimum="5", same_day=True)
        prefs["holdings"]["588260.SH"] = store.settings_to_json(settings)
        prefs["holdings"]["600519.SH"] = store.settings_to_json(Settings())
        backup = tmp_path / "b.json"
        assert store.export_backup(prefs, backup) == 1
        items = store.import_backup(backup, datetime(2026, 12, 14, 10, 30))
        assert list(items) == ["588260.SH"] and items["588260.SH"].same_day is True
        assert items["588260.SH"].entries == settings.entries

        backup.write_text('{"format":2,"holdings":{}}', encoding="utf-8")
        try:
            store.import_backup(backup, datetime(2026, 12, 14))
            raise AssertionError("格式号不对应被拒绝")
        except ValueError:
            pass
        backup.write_text('{"format":1,"holdings":{"588260.SZ":{"entries":"","rate":"","minimum":""}}}', encoding="utf-8")
        try:
            store.import_backup(backup, datetime(2026, 12, 14))
            raise AssertionError("代码与交易所不匹配应被拒绝")
        except ValueError:
            pass

        # 新配置往返
        path = tmp_path / "settings.json"
        prefs["watch"] = ["588260.SH", "600519.SH"]
        prefs["current"] = "600519.SH"
        prefs["names"] = {"600519.SH": "贵州茅台"}
        prefs["alerts"] = {"600519.SH": {"high": "1600"}}
        prefs["alertMode"] = "flash"
        prefs["look"] = store.normalize_look({"layout": "line", "surface": "clear", "scale": 70,
                                              "opacity": 45, "white": True})
        prefs["previous"] = store.default_look()
        prefs["showProfit"] = False
        prefs["showReturn"] = False
        prefs["x"], prefs["y"] = 100, 120
        store.save_prefs(path, prefs)
        loaded = store.load_prefs(path, datetime(2026, 12, 14, 10, 30))
        assert loaded["watch"] == ["588260.SH", "600519.SH"]
        assert loaded["current"] == "600519.SH"
        assert loaded["alerts"]["600519.SH"]["high"] == "1600"
        assert loaded["alertMode"] == "flash"
        assert loaded["look"]["layout"] == "line" and loaded["look"]["surface"] == "clear"
        assert loaded["look"]["scale"] == 70 and loaded["look"]["opacity"] == 45
        assert loaded["look"]["white"] is True
        assert loaded["previous"] == store.default_look()
        assert loaded["showProfit"] is False and loaded["showReturn"] is False
        assert (loaded["x"], loaded["y"]) == (100, 120)
        assert loaded["holdings"]["588260.SH"]["sameDay"] is True

        # 旧版（ui 字段）配置迁移
        old_path = tmp_path / "old.json"
        old_path.write_text(json.dumps({
            "watch": ["600519.SH"], "current": "600519.SH",
            "ui": {"opacity": 80, "theme": "dark", "mini": False, "x": 5, "y": 6},
        }), encoding="utf-8")
        migrated = store.load_prefs(old_path, datetime(2026, 12, 14))
        assert migrated["look"]["surface"] == "dark" and migrated["look"]["layout"] == "full"
        assert migrated["look"]["opacity"] == 80 and (migrated["x"], migrated["y"]) == (5, 6)

        # 非法外观配置回退默认
        bad_path = tmp_path / "bad.json"
        bad_path.write_text(json.dumps({"look": {"layout": "weird", "surface": "glass", "scale": 100,
                                                 "opacity": 100, "white": False}}), encoding="utf-8")
        bad = store.load_prefs(bad_path, datetime(2026, 12, 14))
        assert bad["look"] == store.default_look() and bad["alertMode"] == "tray"


def test_legacy_migration():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        old_home = os.environ.get("LOCALAPPDATA")
        old_env = os.environ.get(store.HOME_ENV)
        os.environ["LOCALAPPDATA"] = str(tmp_path)
        os.environ.pop(store.HOME_ENV, None)
        try:
            legacy = tmp_path / "PeekPy" / "settings.json"
            legacy.parent.mkdir(parents=True)
            legacy.write_text('{"watch": ["600519.SH"]}', encoding="utf-8")
            target = store.settings_path()
            assert target == tmp_path / "DingYiXia" / "settings.json"
            assert store.migrate_legacy_settings(target) is True
            assert target.read_text(encoding="utf-8") == legacy.read_text(encoding="utf-8")
            assert legacy.exists()  # 旧文件保留
            assert store.migrate_legacy_settings(target) is False  # 已存在不覆盖
            os.environ[store.HOME_ENV] = str(tmp_path / "custom")
            assert store.settings_path() == tmp_path / "custom" / "settings.json"
            assert store.legacy_settings_path() is None
        finally:
            if old_home is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = old_home
            if old_env is None:
                os.environ.pop(store.HOME_ENV, None)
            else:
                os.environ[store.HOME_ENV] = old_env


def test_trading_calendar():
    # 2026 已收录
    assert core.trading_date(datetime(2026, 10, 1)) is False
    assert core.trading_date(datetime(2026, 12, 14)) is True
    # 2027 已收录：元旦 / 春节 / 清明 / 劳动节 / 端午 / 中秋 / 国庆
    for closed in ((1, 1), (2, 5), (2, 8), (2, 12), (4, 5), (5, 3), (5, 5),
                   (6, 9), (9, 15), (10, 1), (10, 7)):
        assert core.trading_date(datetime(2027, *closed)) is False, closed
    for opened in ((1, 4), (2, 15), (4, 6), (5, 6), (6, 10), (9, 16), (10, 8)):
        assert core.trading_date(datetime(2027, *opened)) is True, opened
    # 未收录年份退化为仅周末判断
    assert core.trading_date(datetime(2030, 1, 1)) is True
    assert core.trading_date(datetime(2030, 1, 5)) is False


def test_next_due():
    assert core.next_due(datetime(2026, 12, 14, 10, 30, 0), True) == datetime(2026, 12, 14, 10, 30, 5)
    assert core.next_due(datetime(2026, 12, 14, 9, 29, 57), True) == datetime(2026, 12, 14, 9, 30, 0)
    assert core.next_due(datetime(2026, 12, 14, 15, 0, 30), True) == datetime(2026, 12, 14, 15, 0, 45)
    assert core.next_due(datetime(2026, 12, 14, 15, 30, 0), True) == datetime(2026, 12, 14, 15, 35, 0)
    assert core.next_due(datetime(2026, 12, 14, 15, 30, 0), False) == datetime(2026, 12, 14, 15, 30, 30)
    # 收盘前仍按 5 秒节奏轮询
    assert core.next_due(datetime(2026, 12, 14, 14, 59, 55), False) == datetime(2026, 12, 14, 15, 0, 0)
    # 轮询窗口跨过开盘节点时对齐 9:30
    assert core.next_due(datetime(2026, 12, 14, 9, 29, 50), False) == datetime(2026, 12, 14, 9, 30, 0)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS", name)
    print("全部离线检查通过。")


if __name__ == "__main__":
    main()
