"""应用控制器：状态、轮询、提醒、托盘、热键与设置面板（对齐原版 Program.cs）。"""
from __future__ import annotations

import ctypes
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import QMessageBox, QMenu, QSystemTrayIcon

import core
import icons
import quotes
import store
from card import TickerCard
from core import AlertRule, Fees, Position, Problem, Security, Settings, now_cn
from options_panel import OptionsPanel

STARTUP_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_NAME = "Peek.YiYan.Python"


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p), ("message", ctypes.c_uint),
        ("wParam", ctypes.c_size_t), ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_uint), ("pt_x", ctypes.c_long), ("pt_y", ctypes.c_long),
    ]


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = _MSG.from_address(int(message))
                if msg.message == 0x0312 and msg.wParam == 1:
                    self.callback()
                    return True, 0
            except Exception:  # noqa: BLE001
                pass
        return False, 0


class PeekApp(QObject):
    polled = Signal(object)

    def __init__(self, qapp):
        super().__init__()
        self.qapp = qapp
        self.path = store.settings_path()
        self.prefs = store.load_prefs(self.path, now_cn())
        self.quotes: dict[str, core.Quote] = {}
        self.errors: dict[str, bool] = {}
        self.busy = False
        self.next_due: datetime | None = None
        self.modal = False
        self.hotkey_registered = False
        self.options: OptionsPanel | None = None
        self._last_status: tuple | None = None
        self.polled.connect(self._on_polled)

        self.card = TickerCard(self)
        self._hotkey_filter = HotkeyFilter(self.toggle)
        self.qapp.installNativeEventFilter(self._hotkey_filter)
        self._build_tray()

        if self.prefs["current"] is None:
            self.card.go_search()
        else:
            self.card.go_watch()

        if isinstance(self.prefs.get("x"), int) and isinstance(self.prefs.get("y"), int):
            self.card.move(self.prefs["x"], self.prefs["y"])
            self.card.keep_visible()
        else:
            screen = self.qapp.primaryScreen()
            if screen is not None:
                area = screen.availableGeometry()
                self.card.move(area.left() + (area.width() - self.card.width()) // 2,
                               area.top() + (area.height() - self.card.height()) // 2)
        self.card.show()
        self.card.raise_()
        self.card.activateWindow()
        self.enable_hotkey(self.prefs.get("shortcut", True))
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)
        self._timer.start(1000)
        self.tick()

    # ---------- 查询辅助 ----------
    @property
    def current(self) -> str | None:
        current = self.prefs.get("current")
        if current in self.prefs["watch"]:
            return current
        return self.prefs["watch"][0] if self.prefs["watch"] else None

    @property
    def watch(self) -> list[str]:
        return self.prefs["watch"]

    def display_name(self, ident: str | None) -> str:
        if ident is None:
            return "等待报价"
        q = self.quotes.get(ident)
        if q is not None:
            return q.name
        return self.prefs["names"].get(ident, "等待报价")

    def quote(self, ident: str) -> core.Quote | None:
        return self.quotes.get(ident)

    def failed(self, ident: str) -> bool:
        return self.errors.get(ident, False)

    def settings_for(self, ident: str) -> Settings:
        raw = self.prefs["holdings"].get(ident)
        if not raw:
            return Settings()
        return store._settings_from_json(raw)

    def position(self, ident: str) -> tuple[Position, Fees]:
        s = Security.parse(ident)
        fees = Fees(None, Decimal("5"), stock=not s.fund)
        settings = self.settings_for(ident)
        try:
            lots, fees = settings.parse(now_cn(), s)
        except Problem:
            lots = []
        return Position(lots, same_day=bool(s.fund and settings.same_day)), fees

    # ---------- 保存 ----------
    def save(self) -> bool:
        try:
            store.save_prefs(self.path, self.prefs)
            return True
        except OSError as exc:
            QMessageBox.warning(self.card, "一眼", "无法保存设置，本次修改未写入。\n" + str(exc))
            return False

    # ---------- 外观 ----------
    def change_look(self, rebuild: bool = True, **changes) -> None:
        look = {**self.prefs["look"], **changes}
        if look.get("layout") != "mini":
            self.prefs["previous"] = None
        self.prefs["look"] = store.normalize_look(look)
        self.save()
        self.card.draw()

    def toggle_discreet(self) -> None:
        if self.prefs.get("previous") is not None:
            self.prefs["look"] = self.prefs["previous"]
            self.prefs["previous"] = None
        else:
            self.prefs["previous"] = dict(self.prefs["look"])
            self.prefs["look"] = store.discreet_look()
        self.save()
        self.card.draw()
        if self.options is not None and self.options.isVisible() and self.options.tab == 0:
            self.options.draw()

    def reset_look(self) -> None:
        self.prefs["look"] = store.default_look()
        self.prefs["previous"] = None
        self.save()
        self.card.draw()
        if self.options is not None and self.options.isVisible() and self.options.tab == 0:
            self.options.draw()

    def toggle_show_profit(self) -> None:
        self.prefs["showProfit"] = not self.prefs["showProfit"]
        self.save()
        self.card.draw()

    def set_show_return(self, value: bool) -> None:
        self.prefs["showReturn"] = bool(value)
        self.save()
        self.card.draw()

    def zoom(self, step: int) -> None:
        if self.card.inspecting or self.card.page != "watch":
            return
        scale = max(55, min(150, int(self.prefs["look"]["scale"]) + step))
        self.change_look(scale=scale)
        if self.options is not None and self.options.isVisible() and self.options.tab == 0:
            self.options.draw()

    # ---------- 自选 ----------
    def commit_search(self, q: core.Quote) -> None:
        ident = q.security.id
        watch = self.prefs["watch"]
        if ident not in watch:
            if len(watch) >= 12:
                dropped = watch.pop(0)
                self.quotes.pop(dropped, None)
                self.errors.pop(dropped, None)
                if self.options is not None and self.options.alert_target == dropped:
                    self.options.alert_target = None
            watch.append(ident)
        self.prefs["names"][ident] = q.name
        self.quotes[ident] = q
        self.errors[ident] = False
        self.prefs["current"] = ident
        self.save()
        self.card.expanded = False
        self.card.inspecting = False
        self.card.go_watch()
        self.next_due = now_cn() + timedelta(seconds=3)

    def switch_symbol(self, ident: str) -> None:
        if ident not in self.prefs["watch"] or self.prefs.get("current") == ident:
            return
        self.prefs["current"] = ident
        self.save()
        self.card.expanded = False
        self.card.inspecting = False
        if ident not in self.quotes:
            self.next_due = now_cn()
        self.card.draw()

    def remove_watch(self, ident: str) -> None:
        if ident in self.prefs["watch"]:
            self.prefs["watch"].remove(ident)
        self.quotes.pop(ident, None)
        self.errors.pop(ident, None)
        if self.prefs.get("current") == ident:
            self.prefs["current"] = self.prefs["watch"][0] if self.prefs["watch"] else None
        self.save()
        if self.options is not None and self.options.isVisible() and self.options.tab == 1:
            self.options.draw()
        self.card.draw()

    # ---------- 持仓 ----------
    def apply_settings(self, ident: str, settings: Settings) -> None:
        s = Security.parse(ident)
        settings.parse(now_cn(), s)
        self.prefs["holdings"][ident] = store.settings_to_json(settings)
        self.save()

    # ---------- 提醒 ----------
    def rule_for(self, ident: str) -> AlertRule | None:
        raw_rule = self.prefs["alerts"].get(ident)
        if not raw_rule:
            return None
        high = core.number(raw_rule.get("high", ""))
        low = core.number(raw_rule.get("low", ""))
        if high is None and low is None:
            return None
        return AlertRule(high, low)

    def set_alert(self, ident: str, rule: AlertRule) -> None:
        if rule.active:
            out = {}
            if rule.high is not None:
                out["high"] = _raw_decimal(rule.high)
            if rule.low is not None:
                out["low"] = _raw_decimal(rule.low)
            self.prefs["alerts"][ident] = out
        else:
            self.prefs["alerts"].pop(ident, None)
        self.save()
        if self.card.page == "watch":
            self.card.draw()

    def alert_text(self, ident: str) -> str:
        rule = self.rule_for(ident)
        if rule is None:
            return ""
        s = Security.parse(ident)
        parts = []
        if rule.high is not None:
            parts.append("上破 " + core.show(rule.high, s.digits))
        if rule.low is not None:
            parts.append("下破 " + core.show(rule.low, s.digits))
        return " / ".join(parts)

    def clear_unread(self) -> None:
        if self.prefs.get("unread"):
            self.prefs["unread"] = False
            self.save()
            self.update_tray()

    def _check_alert(self, ident: str, q: core.Quote, now: datetime) -> bool:
        rule = self.rule_for(ident)
        if rule is None:
            return False
        hit = rule.check(q, q.security, now)
        if hit is None:
            return False
        self.set_alert(ident, rule)
        self.prefs["latest"] = f"{q.security.code} · {hit} · {q.time:%m-%d %H:%M:%S}"
        self.prefs["unread"] = True
        self.save()
        self.update_tray()
        if self.options is not None and self.options.isVisible() and self.options.update_rule:
            self.options.update_rule()
        self.tray.showMessage("一眼", "已达到设定价位，请在系统托盘查看。",
                              QSystemTrayIcon.Information, 5000)
        return True

    # ---------- 轮询 ----------
    def tick(self) -> None:
        if self.current is None:
            return
        now = now_cn()
        if (self.next_due is None or now >= self.next_due) and not self.busy:
            self.next_due = now + timedelta(seconds=60)  # 占位
            self.refresh()
        if self.card.page == "watch":
            statuses = tuple(core.status_text(self.quotes.get(i), self.failed(i), now)
                             for i in self.watch)
            if statuses != self._last_status:
                self._last_status = statuses
                self.card.draw()
        elif self.card.page == "holdings" and self.card._update_value is not None:
            self.card._update_value()

    def refresh_now(self) -> None:
        if self.busy:
            return
        self.next_due = now_cn()
        self.tick()

    def refresh(self) -> None:
        ids = list(self.watch)
        if not ids or self.busy:
            return
        self.busy = True
        prevs = {i: self.quotes.get(i) for i in ids}

        def one(ident: str) -> core.Quote | Exception:
            s = Security.parse(ident)
            try:
                q = quotes.fetch_quote(s)
                if not quotes.usable(q, prevs.get(ident), now_cn()):
                    raise quotes.QuoteError("行情延迟或时间回退")
                return q
            except Exception as exc:  # noqa: BLE001
                return exc

        def work() -> None:
            try:
                with ThreadPoolExecutor(max_workers=min(6, len(ids))) as pool:
                    results = dict(zip(ids, pool.map(one, ids)))
            except Exception as exc:  # noqa: BLE001
                results = {i: exc for i in ids}
            self.polled.emit(results)

        threading.Thread(target=work, daemon=True).start()

    def _on_polled(self, results: dict) -> None:
        now = now_cn()
        any_ok = False
        changed = False
        for ident, res in results.items():
            if ident not in self.watch:
                continue
            if isinstance(res, core.Quote):
                old = self.quotes.get(ident)
                if old is None or res.time >= old.time:
                    self.quotes[ident] = res
                    if self.prefs["names"].get(ident) != res.name:
                        self.prefs["names"][ident] = res.name
                        changed = True
                    self.errors[ident] = False
                    any_ok = True
                    if self._check_alert(ident, res, now):
                        changed = False  # _check_alert 已保存
                else:
                    self.errors[ident] = True
            else:
                self.errors[ident] = True
        self.busy = False
        self.next_due = _next_due(now, any_ok)
        if changed:
            self.save()
        if self.card.page == "watch":
            self.card.draw()
        elif self.card.page == "holdings" and self.card._update_value is not None:
            self.card._update_value()

    # ---------- 托盘 ----------
    def _tray_icon(self, unread: bool) -> QIcon:
        pm = icons.app_pixmap(64)
        if unread:
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(32, 0, 32, 32)
            p.setBrush(QColor("#DC3545"))
            p.drawEllipse(36, 4, 24, 24)
            p.end()
        return QIcon(pm)

    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(self._tray_icon(bool(self.prefs["unread"])), self)
        self.tray.setToolTip("一眼 · 单击显示或隐藏，右键打开菜单")
        self._menu = QMenu()
        self._menu.aboutToShow.connect(self._rebuild_menu)
        self.tray.setContextMenu(self._menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _rebuild_menu(self) -> None:
        self._menu.clear()
        menu = self._menu
        menu.addAction("隐藏盯盘窗口" if self.card.isVisible() else "显示盯盘窗口", self.toggle)
        menu.addSeparator()
        if self.card.page == "watch" or self.current is None:
            menu.addAction("通用设置与备份…", lambda: self.open_options(2))
        if self.card.page == "watch":
            menu.addAction("● 到价提醒…" if self.prefs["unread"] else "到价提醒…",
                           lambda: self.open_options(1))
            menu.addAction("浮窗外观…", lambda: self.open_options(0))
            menu.addAction("退出低调模式" if self.prefs.get("previous") is not None else "低调模式",
                           self.toggle_discreet)
            menu.addAction("恢复默认外观", self.reset_look)
            menu.addSeparator()
            menu.addAction("切换股票代码…", self.card.go_search)
            menu.addAction("管理持仓…", self.card.show_holdings)
            menu.addSeparator()
        menu.addAction("退出一眼", self.quit)

    def _tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.Trigger:
            self.toggle()

    def update_tray(self) -> None:
        unread = bool(self.prefs.get("unread"))
        self.tray.setIcon(self._tray_icon(unread))
        self.tray.setToolTip("一眼 · 有到价提醒，右键查看" if unread
                             else "一眼 · 单击显示或隐藏，右键打开菜单")

    # ---------- 窗口 ----------
    def save_position(self, widget) -> None:
        pos = widget.pos()
        if self.prefs.get("x") != pos.x() or self.prefs.get("y") != pos.y():
            self.prefs["x"] = pos.x()
            self.prefs["y"] = pos.y()
            self.save()

    def hide_all(self) -> None:
        self.card._click_timer.stop()
        self.close_options()
        self.card.hide()
        if self.card.inspecting and self.card.page == "watch":
            self.card.inspecting = False
            self.card.draw()

    def reveal(self) -> None:
        self.card.show()
        self.card.raise_()
        self.card.activateWindow()
        self.card.keep_visible()

    def toggle(self) -> None:
        if self.card.isVisible():
            self.hide_all()
        else:
            self.reveal()

    # ---------- 设置面板 ----------
    def open_options(self, tab: int) -> None:
        if self.modal or (self.card.page != "watch" and self.current is not None):
            return
        self.card._click_timer.stop()
        if self.card.inspecting:
            self.card.inspecting = False
            self.card.draw()
        if not self.card.isVisible():
            self.reveal()
        if self.options is None:
            self.options = OptionsPanel(self)
        self.options.tab = tab
        self.options.alert_target = self.current
        self.options.alert_result = None
        self.options.draw()
        self.position_options()
        self.options.show()
        self.options.raise_()
        self.options.activateWindow()
        self.options.keep_visible()

    def position_options(self) -> None:
        if self.options is None:
            return
        opt = self.options
        card = self.card
        x = card.x() + max(348, card.width()) + 14
        y = card.y()
        screen = card.screen() or self.qapp.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            if x + opt.width() > area.right():
                alt = card.x() - opt.width() - 14
                if alt >= area.left():
                    x = alt
            x = max(area.left(), min(x, max(area.left(), area.right() - opt.width())))
            y = max(area.top(), min(y, max(area.top(), area.bottom() - opt.height())))
        opt.move(x, y)

    def close_options(self) -> None:
        if self.options is not None:
            self.options.update_rule = None
            self.options.hide()

    # ---------- 快捷键 ----------
    def handle_shortcut(self, event, source) -> bool:
        if self.modal:
            return False
        mods = event.modifiers()
        if not (mods & Qt.ControlModifier) or (mods & ~(Qt.ControlModifier | Qt.ShiftModifier)):
            return False
        key = event.key()
        if key == Qt.Key_Q:
            self.quit()
        elif key == Qt.Key_W:
            if source is self.options:
                self.close_options()
            else:
                self.hide_all()
        elif key == Qt.Key_Comma:
            self.open_options(0)
        elif key in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom(5)
        elif key in (Qt.Key_Minus, Qt.Key_Underscore):
            self.zoom(-5)
        else:
            return False
        return True

    def enable_hotkey(self, on: bool) -> None:
        try:
            hwnd = int(self.card.winId())
            u = ctypes.windll.user32
            if on and not self.hotkey_registered:
                self.hotkey_registered = bool(u.RegisterHotKey(hwnd, 1, 0x4003, 0x47))
            elif not on and self.hotkey_registered:
                u.UnregisterHotKey(hwnd, 1)
                self.hotkey_registered = False
        except (AttributeError, OSError):
            self.hotkey_registered = False

    def set_shortcut_enabled(self, enable: bool) -> None:
        old = self.prefs.get("shortcut", True)
        self.enable_hotkey(enable)
        self.prefs["shortcut"] = bool(enable)
        if not self.save():
            self.prefs["shortcut"] = old
            self.enable_hotkey(bool(old))

    # ---------- 开机自启 ----------
    def login_enabled(self) -> bool:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_KEY) as key:
            try:
                value, _ = winreg.QueryValueEx(key, STARTUP_NAME)
            except FileNotFoundError:
                return False
        return str(value).lower() == _startup_command().lower()

    def set_login(self, enabled: bool) -> None:
        import winreg
        with winreg.CreateSubKey(winreg.HKEY_CURRENT_USER, STARTUP_KEY) as key:
            if enabled:
                winreg.SetValueEx(key, STARTUP_NAME, 0, winreg.REG_SZ, _startup_command())
            else:
                try:
                    winreg.DeleteValue(key, STARTUP_NAME)
                except FileNotFoundError:
                    pass

    def quit(self) -> None:
        self.save_position(self.card)
        self.close_options()
        self.enable_hotkey(False)
        self.tray.hide()
        self.qapp.quit()



def _raw_decimal(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _next_due(now: datetime, ok: bool) -> datetime:
    if core.expecting(now):
        delay = 5
    elif not ok:
        delay = 30
    else:
        delay = 15 if 150000 < core.hms(now) < 150200 else 300
    nxt = now + timedelta(seconds=delay)
    if core.trading_date(now):
        for t in (93000, 130000, 150010):
            candidate = now.replace(hour=t // 10000, minute=t // 100 % 100,
                                    second=t % 100, microsecond=0)
            if now < candidate < nxt:
                nxt = candidate
    return nxt


def _startup_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    exe = Path(sys.executable)
    runner = exe.with_name("pythonw.exe")
    if not runner.exists():
        runner = exe
    main_py = Path(__file__).resolve().with_name("main.py")
    return f'"{runner}" "{main_py}"'
