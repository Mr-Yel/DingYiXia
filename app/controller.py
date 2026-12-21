"""应用控制器：状态、轮询调度、到价提醒、设置面板与窗口显隐。"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QMessageBox, QSystemTrayIcon

from app.core import (
    AlertRule, Fees, Position, Problem, Quote, Security, Settings, next_due,
    now_cn, number, raw, show, status_text,
)
from app.data import quotes, store
from app.shortcuts import HotkeyFilter, ShortcutMixin
from app.startup import StartupMixin
from app.tray import TrayMixin
from app.ui.alert_popup import AlertPopup
from app.ui.card import TickerCard
from app.ui.options_panel import OptionsPanel


class DingApp(TrayMixin, ShortcutMixin, StartupMixin, QObject):
    polled = Signal(object)

    def __init__(self, qapp):
        super().__init__()
        self.qapp = qapp
        self.path = store.settings_path()
        store.migrate_legacy_settings(self.path)
        self.prefs = store.load_prefs(self.path, now_cn())
        self.quotes: dict[str, object] = {}
        self.errors: dict[str, bool] = {}
        self.position_errors: dict[str, str] = {}
        self.busy = False
        self.next_due: datetime | None = None
        self.modal = False
        self.hotkey_registered = False
        self.options: OptionsPanel | None = None
        self._alert_popup: AlertPopup | None = None
        self._alert_queue: list[tuple[str, object, str]] = []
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

    def quote(self, ident: str):
        return self.quotes.get(ident)

    def failed(self, ident: str) -> bool:
        return self.errors.get(ident, False)

    def settings_for(self, ident: str) -> Settings:
        raw_settings = self.prefs["holdings"].get(ident)
        if not raw_settings:
            return Settings()
        return store.settings_from_json(raw_settings)

    def position(self, ident: str) -> tuple[Position, Fees]:
        """解析持仓；记录无法解析的原因，调用方可用 position_error() 取回并提示用户。"""
        s = Security.parse(ident)
        fees = Fees(None, Decimal("5"), stock=not s.fund)
        settings = self.settings_for(ident)
        self.position_errors.pop(ident, None)
        try:
            lots, fees = settings.parse(now_cn(), s)
        except Problem as exc:
            self.position_errors[ident] = str(exc)
            lots = []
        return Position(lots, same_day=bool(s.fund and settings.same_day)), fees

    def position_error(self, ident: str) -> str | None:
        return self.position_errors.get(ident)

    # ---------- 保存 ----------
    def save(self) -> bool:
        try:
            store.save_prefs(self.path, self.prefs)
            return True
        except OSError as exc:
            QMessageBox.warning(self.card, "盯一下", "无法保存设置，本次修改未写入。\n" + str(exc))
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

    def set_alert_mode(self, mode: str) -> None:
        if mode not in store.ALERT_MODES or self.prefs.get("alertMode", "tray") == mode:
            return
        self.prefs["alertMode"] = mode
        self.save()

    def _enqueue_alert(self, ident: str, q, hit: str) -> None:
        self._alert_queue.append((ident, q, hit))
        self._show_next_alert()

    def _show_next_alert(self) -> None:
        if self._alert_popup is not None or not self._alert_queue:
            return
        ident, q, hit = self._alert_queue.pop(0)
        mode = self.prefs.get("alertMode", "tray")
        if mode == "tray":
            self.tray.showMessage("盯一下", f"{ident} · {hit}",
                                  QSystemTrayIcon.Information, 5000)
            if self._alert_queue:
                QTimer.singleShot(0, self._show_next_alert)
            return
        popup = AlertPopup(ident, q.name, q.security, q, hit, flash=(mode == "flash"))
        popup.acknowledged.connect(self._acknowledge_alert)
        self._alert_popup = popup
        popup.show()

    def _acknowledge_alert(self) -> None:
        popup = self._alert_popup
        self._alert_popup = None
        if popup is not None:
            popup.close()
            popup.deleteLater()
        if self._alert_queue:
            QTimer.singleShot(0, self._show_next_alert)

    def close_alerts(self) -> None:
        self._alert_queue.clear()
        popup = self._alert_popup
        self._alert_popup = None
        if popup is not None:
            popup.force_close()
            popup.deleteLater()

    def zoom(self, step: int) -> None:
        if self.card.inspecting or self.card.page != "watch":
            return
        scale = max(55, min(150, int(self.prefs["look"]["scale"]) + step))
        self.change_look(scale=scale)
        if self.options is not None and self.options.isVisible() and self.options.tab == 0:
            self.options.draw()

    # ---------- 自选 ----------
    def commit_search(self, q) -> None:
        ident = q.security.id
        watch = self.prefs["watch"]
        if ident not in watch:
            if len(watch) >= 12:
                dropped = watch.pop(0)
                self._forget(dropped)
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
        if ident not in self.prefs["watch"]:
            return
        self.prefs["watch"].remove(ident)
        self._forget(ident)
        if self.prefs.get("current") == ident:
            self.prefs["current"] = self.prefs["watch"][0] if self.prefs["watch"] else None
            if self.prefs["current"] is not None and self.prefs["current"] not in self.quotes:
                self.next_due = now_cn()
        self.save()
        if self.options is not None and self.options.isVisible() and self.options.tab == 1:
            if self.options.alert_target == ident:
                self.options.alert_target = self.current
            self.options.draw()
        self.card.draw()

    def _forget(self, ident: str) -> None:
        self.quotes.pop(ident, None)
        self.errors.pop(ident, None)
        self.position_errors.pop(ident, None)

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
        high = number(raw_rule.get("high", ""))
        low = number(raw_rule.get("low", ""))
        if high is None and low is None:
            return None
        return AlertRule(high, low)

    def set_alert(self, ident: str, rule: AlertRule) -> None:
        if rule.active:
            out = {}
            if rule.high is not None:
                out["high"] = raw(rule.high)
            if rule.low is not None:
                out["low"] = raw(rule.low)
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
            parts.append("上破 " + show(rule.high, s.digits))
        if rule.low is not None:
            parts.append("下破 " + show(rule.low, s.digits))
        return " / ".join(parts)

    def clear_unread(self) -> None:
        if self.prefs.get("unread"):
            self.prefs["unread"] = False
            self.save()
            self.update_tray()

    def _check_alert(self, ident: str, q, now: datetime) -> bool:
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
        if self.prefs.get("alertMode", "tray") == "tray":
            self.tray.showMessage("盯一下", "已达到设定价位，请在系统托盘查看。",
                                  QSystemTrayIcon.Information, 5000)
        else:
            self._enqueue_alert(ident, q, hit)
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
            statuses = tuple(status_text(self.quotes.get(i), self.failed(i), now)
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

        def one(ident: str):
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
            if isinstance(res, Quote):
                old = self.quotes.get(ident)
                if old is None or res.time >= old.time:
                    self.quotes[ident] = res
                    if self.prefs["names"].get(ident) != res.name:
                        self.prefs["names"][ident] = res.name
                        changed = True
                    self.errors[ident] = False
                    any_ok = True
                    self._check_alert(ident, res, now)  # 触发时自行保存
                else:
                    self.errors[ident] = True
            else:
                self.errors[ident] = True
        self.busy = False
        self.next_due = next_due(now, any_ok)
        if changed:
            self.save()
        if self.card.page == "watch":
            self.card.draw()
        elif self.card.page == "holdings" and self.card._update_value is not None:
            self.card._update_value()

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

    def quit(self) -> None:
        self.save_position(self.card)
        self.close_alerts()
        self.close_options()
        self.enable_hotkey(False)
        self.tray.hide()
        self.qapp.quit()
