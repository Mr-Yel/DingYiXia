"""浮窗主卡片：Watch 页渲染、窗口交互与页面切换（对齐原版 Card.cs / Program.cs）。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QCheckBox, QDateEdit, QLineEdit,
    QScrollArea, QSlider, QVBoxLayout, QWidget,
)

import core
import icons
from core import Security, now_cn, show, status_text
from pages import PageMixin, note
from store import default_look
from theme import (
    BLUE, DARK_MUTED, DARK_ORANGE, GREEN, INK, MUTED, RED, Box, Divider,
    FitText, button, col, columns, font, lbl, pair, row, row_center,
    stretch_centered,
)
from widgets import Tap, LookupBridge, scroll_rows, tap

INTERACTIVE = (QAbstractButton, QLineEdit, QDateEdit, QCheckBox, QSlider, Tap, QScrollArea)


class Dot(QWidget):
    def __init__(self, size: int, color: str, parent=None):
        super().__init__(parent)
        self._color = color
        self.setFixedSize(size, size)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self._color))
        p.drawEllipse(0, 0, self.width(), self.height())
        p.end()


def surface_bg(surface: str):
    if surface == "clear":
        return QColor(0, 0, 0, 1)  # 可点击命中
    if surface == "light":
        return QColor(251, 252, 255, 0xBD)
    if surface == "dark":
        return QColor(0x19, 0x1E, 0x27, 0xCD)
    return ("grad", QColor(248, 250, 251, 253), QColor(241, 231, 236, 243))


class TickerCard(PageMixin, QWidget):
    def __init__(self, app):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.app = app
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("一眼 · Peek")
        self.page = "watch"
        self.inspecting = False
        self.expanded = False
        self.topmost = True
        self.back = None
        self.origin: QPoint | None = None
        self._content: QWidget | None = None
        self._search = None
        self._update_value = None
        self._press: QPoint | None = None
        self._press_ident: str | None = None
        self._drag_offset: QPoint | None = None
        self._dragging = False
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(QApplication.doubleClickInterval() or 500)
        self._click_timer.timeout.connect(self._click_restore)
        self._bridge = LookupBridge(self)
        self._bridge.found.connect(self._search_found)

    # ---------- 页面切换 ----------
    def go_watch(self) -> None:
        self._stop_lookup()
        self._update_value = None
        self.page = "watch"
        self.inspecting = False
        self.back = None
        self.draw()

    def go_search(self) -> None:
        self.page = "search"
        self.inspecting = False
        self.expanded = False
        self.back = None if self.app.current is None else self.go_watch
        self.draw()

    def show_holdings(self) -> None:
        self._stop_lookup()
        self.page = "holdings"
        self.inspecting = False
        self.back = self.go_watch
        self.draw()

    def show_purchase(self, index: int | None) -> None:
        self._stop_lookup()
        self.page = "purchase"
        self.inspecting = False
        self._purchase_index = index
        self.back = self.show_holdings
        self.draw()

    def show_fees(self) -> None:
        self._stop_lookup()
        self.page = "fees"
        self.inspecting = False
        self.back = self.show_holdings
        self.draw()

    # ---------- 调度 ----------
    def _current_look(self) -> dict:
        return default_look() if self.inspecting else self.app.prefs["look"]

    def _is_compact(self) -> bool:
        return (self.page == "watch" and not self.inspecting
                and self.app.prefs["look"]["layout"] != "full")

    def draw(self) -> None:
        if self.page == "watch" and self.app.current is None:
            self.page = "search"
            self.back = None
        if self.page == "watch":
            self._update_value = None
            self.draw_watch()
        elif self.page == "search":
            self._update_value = None
            self.draw_search()
        elif self.page == "holdings":
            self.draw_holdings()
        elif self.page == "purchase":
            self._update_value = None
            self.draw_purchase(getattr(self, "_purchase_index", None))
        elif self.page == "fees":
            self._update_value = None
            self.draw_fees()

    def _set_card(self, widget: QWidget, opacity: float) -> None:
        if self._content is not None:
            self._content.setParent(None)
            self._content.deleteLater()
        self._content = widget
        widget.setParent(self)
        self._layout.addWidget(widget)
        self._layout.activate()
        self.setWindowOpacity(max(0.1, min(1.0, opacity)))
        hint = widget.sizeHint()
        self.setFixedSize(int(round(hint.width())), int(round(hint.height())))
        self.keep_visible()
        self._install_events(widget)

    def keep_visible(self) -> None:
        if not self.isVisible() and self.width() <= 0:
            return
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        x = max(area.left(), min(self.x(), max(area.left(), area.right() - self.width())))
        y = max(area.top(), min(self.y(), max(area.top(), area.bottom() - self.height())))
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)

    # ---------- Watch 页 ----------
    def draw_watch(self) -> None:
        app = self.app
        self.back = self.exit_inspecting if self.inspecting else None
        look = self._current_look()
        S = look["scale"] / 100.0

        def P(v: float) -> int:
            return int(round(v * S))

        surface = look["surface"]
        dark = surface == "dark" or (surface == "clear" and look["white"])
        ink = "#FFFFFF" if dark else INK
        muted = DARK_MUTED if dark else MUTED
        bg = surface_bg(surface)
        ident = app.current
        if ident is None:
            self.go_search()
            return
        s = Security.parse(ident)
        now = now_cn()
        q = app.quote(ident)
        failed = app.failed(ident)
        status = status_text(q, failed, now)
        valid = q is not None and not failed and q.usable(now)
        pos, fees = app.position(ident)
        estimate = pos.evaluate(q, fees, now) if (valid and q is not None) else None
        last = show(q.last, s.digits) if q is not None else "—"

        if look["layout"] != "full":
            line = look["layout"] == "line"
            ids = list(app.watch)
            if len(ids) <= 1:
                price = lbl(last if valid else "—", 17 * S, ink, True)
                price.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                price.setMinimumWidth(P(46 if s.fund else 41))
                children = [price]
                if line:
                    children.append(lbl("/", 13 * S, muted))
                    avg = pos.average()
                    children.append(lbl(show(avg, 3) if avg is not None else "—", 14 * S, muted))
                    if app.prefs["showReturn"]:
                        pct = estimate.percent if estimate is not None else None
                        gain = "—" if pct is None else show(pct, 2, signed=True) + "%"
                        children.append(lbl("  " + gain, 13 * S, ink, True))
                if status != "交易中":
                    children.append(lbl("◷" if valid else "!", 12 * S, muted))
                content = row_center(6 * S, *children)
                pad = (P(12), P(6), P(12), P(6)) if line else (P(6), P(3), P(6), P(3))
                box = Box(bg, P(12 if line else 8), pad)
                box.body().addWidget(content)
                box.setToolTip(f"{status} · 双击查看详情，右键调节外观")
                self._set_card(box, opacity=look["opacity"] / 100.0)
                return
            # 多个自选：紧凑模式下行式列表，每只一行
            row_widgets: list[QWidget] = []
            for ident in ids:
                info = self._row_info(ident, now)
                rs = info["s"]
                rq = info["q"]
                rvalid = info["valid"]
                selected = ident == app.current
                alert_on = app.rule_for(ident) is not None
                fm = QFontMetrics(font(12 * S))
                name_w = P(112 if alert_on else 120)
                name_txt = fm.elidedText(app.display_name(ident), Qt.ElideRight, name_w)
                row_children: list[QWidget] = []
                if alert_on:
                    row_children.append(Dot(P(6), DARK_ORANGE))
                name_l = lbl(name_txt, 12 * S, ink if rvalid else muted, selected)
                name_l.setFixedWidth(name_w)
                name_l.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                row_children.append(name_l)
                r_price = lbl(show(rq.last, rs.digits) if (rvalid and rq is not None) else "—",
                              14 * S, ink if rvalid else muted, True)
                r_price.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                r_price.setFixedWidth(P(64))
                row_children.append(r_price)
                if line:
                    row_children.append(lbl("/", 11 * S, muted))
                    avg_r = info["avg"]
                    avg_l = lbl(show(avg_r, 3) if avg_r is not None else "—", 12 * S, muted)
                    avg_l.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                    avg_l.setFixedWidth(P(44))
                    row_children.append(avg_l)
                    if app.prefs["showReturn"]:
                        est_r = info["estimate"]
                        pct_r = est_r.percent if (est_r is not None and est_r.percent is not None) else None
                        gain_r = "—" if pct_r is None else show(pct_r, 2, signed=True) + "%"
                        gain_l = lbl(gain_r, 12 * S, ink, True)
                        gain_l.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                        gain_l.setFixedWidth(P(70))
                        row_children.append(gain_l)
                if info["status"] != "交易中":
                    icon_l = lbl("◷" if rvalid else "!", 11 * S, muted)
                    icon_l.setAlignment(Qt.AlignCenter)
                    icon_l.setFixedWidth(P(12))
                    row_children.append(icon_l)
                inner = row_center(5 * S, *row_children)
                inner.setFixedHeight(P(20 if line else 18))
                if selected:
                    row_bg = QColor(255, 255, 255, 34) if dark else QColor(230, 241, 254)
                else:
                    row_bg = None
                row_box = Box(row_bg, P(6), (P(6), P(2), P(6), P(2)))
                row_box.body().addWidget(inner)
                row_box.setProperty("ident", ident)
                tip = "切换到 " + app.display_name(ident)
                alert_txt = app.alert_text(ident)
                if alert_txt:
                    tip += "（到价提醒：" + alert_txt + "）"
                row_box.setToolTip(tip)
                row_widgets.append(row_box)
            content = col(2 * S, *row_widgets)
            pad = (P(12), P(6), P(12), P(6)) if line else (P(6), P(3), P(6), P(3))
            box = Box(bg, P(12 if line else 8), pad)
            box.body().addWidget(content)
            box.setToolTip("单击行切换 · 双击查看详情 · 右键调节外观")
            self._set_card(box, opacity=look["opacity"] / 100.0)
            return

        # ------ 完整模式 ------
        fm = QFontMetrics(font(15 * S, True))
        name_text = fm.elidedText(app.display_name(ident), Qt.ElideRight, P(112))
        search_glyph = icons.Glyph(icons.SEARCH, BLUE, P(18), stroke=1.5)
        name_content = pair(
            lbl(name_text, 15 * S, ink, True),
            row(3 * S, lbl(" " + s.code, 12 * S, muted), search_glyph),
        )
        name_btn = tap(name_content, self.go_search, pad=(3 * S, 3 * S, 3 * S, 3 * S),
                       tooltip="切换股票代码")
        header_icons: list[QWidget] = []
        if self.inspecting:
            header_icons.append(icons.IconButton(icons.BACK_SMALL, "返回小窗",
                                                 self.exit_inspecting, ink, size=P(18)))
        header_icons.append(icons.IconButton(icons.HALF, "浮窗外观 (Ctrl+,)",
                                             lambda: app.open_options(0), ink, fill=True, size=P(18)))
        header_icons.append(icons.IconButton(
            icons.PIN, "取消置顶" if self.topmost else "窗口置顶",
            self.toggle_topmost, ink, fill=self.topmost, size=P(18)))
        header_icons.append(icons.IconButton(icons.SLIDERS, "管理持仓",
                                             self.show_holdings, ink, size=P(18)))
        header_icons.append(icons.IconButton(icons.CLOSE, "隐藏到系统托盘 (Ctrl+W)",
                                             app.hide_all, ink, size=P(18)))
        header = pair(name_btn, row(0, *header_icons))

        def metric(title: str, value, digits: int, align) -> QWidget:
            lab = lbl(title, 12 * S, muted)
            lab.setAlignment(align | Qt.AlignVCenter)
            text = show(value, digits) if value is not None else "—"
            return col(2 * S, lab, FitText(text, 16 * S, ink, True, align))

        avg = pos.average()
        prices = columns(
            (-1, FitText(last if valid else "—", 43 * S, ink if valid else muted, True)),
            (P(96), metric("含费成本", avg, 3, Qt.AlignRight)),
        )

        eye = icons.IconButton(
            icons.CLOSED_EYE if app.prefs["showProfit"] else icons.EYE,
            "隐藏卖出净盈亏" if app.prefs["showProfit"] else "显示卖出净盈亏",
            app.toggle_show_profit, muted, size=P(18))
        has_lots = pos.shares > 0
        if not has_lots:
            profit: QWidget = stretch_centered(
                button("添加买入记录", self.show_holdings, 13 * S, dark=dark))
        elif q is not None and any(l.date > core.day_int(q.time) for l in pos.lots):
            profit = lbl("报价早于买入日，等待新行情", 13 * S, muted)
        elif not app.prefs["showProfit"]:
            profit = columns((0, eye), (-1, Divider()))
        else:
            p = estimate.profit if estimate is not None else None
            if p is None:
                result = "—"
            else:
                result = show(p, 2, signed=True) + "   " + show(estimate.percent, 2, signed=True) + "%"
            color = RED if (p is not None and p > 0) else GREEN if (p is not None and p < 0) else ink
            amount = FitText(result, 16 * S, color, True, Qt.AlignRight)
            left = row_center(4 * S, lbl("卖出净盈亏", 13 * S, muted), eye)
            profit = columns((0, left), (-1, amount))
            if not valid:
                tip = "等待有效报价"
            elif p is None:
                tip = "当前没有可卖份额"
            else:
                tip = "可卖部分按" + ("买盘" if estimate.from_book else "最新价") + "估算，已计入买卖费用"
            profit.setToolTip(tip)

        levels = columns(
            (-1, metric("跌停价", q.lower if q is not None else None, s.digits, Qt.AlignLeft)),
            (-1, metric("今开", q.open if q is not None else None, s.digits, Qt.AlignHCenter)),
            (-1, metric("涨停价", q.upper if q is not None else None, s.digits, Qt.AlignRight)),
        )

        dot_color = (GREEN if status == "交易中"
                     else DARK_ORANGE if (failed or status == "行情过期") else muted)
        src_text = "" if q is None else f"{q.source} · {q.time:%m-%d %H:%M:%S}"
        footer = pair(
            row_center(7 * S, Dot(P(7), dot_color), lbl(status, 11 * S, muted),
                       lbl(src_text, 11 * S, muted)),
            icons.IconButton(icons.REFRESH, "刷新行情", app.refresh_now, muted, size=P(18)),
        )

        body_children: list[QWidget | None] = [
            header, prices, profit,
            Divider() if (not has_lots or app.prefs["showProfit"]) else None,
            levels, footer,
        ]
        if len(app.watch) > 1:
            body_children.insert(1, self._watch_list(P, ink, muted, dark, S))
        if has_lots:
            body_children.append(stretch_centered(icons.IconButton(
                icons.CHEVRON_UP if self.expanded else icons.CHEVRON_DOWN,
                "收起持仓金额" if self.expanded else "展开当前市值和已锁定部分",
                self.toggle_expanded, muted, size=P(18))))
            if self.expanded:
                def money(v) -> str:
                    return "—" if v is None else "¥" + show(v)

                av = estimate.available if estimate is not None else None
                lk = estimate.locked if estimate is not None else None
                amounts = columns(
                    (-1, col(3 * S, lbl("当前市值", 12 * S, muted), FitText(money(av), 16 * S, ink, True))),
                    (-1, col(3 * S, lbl("已锁定", 12 * S, muted), FitText(money(lk), 16 * S, ink, True))),
                )
                amounts.setToolTip("当前市值只计可卖份额，已锁定部分单独列出，均未扣卖出费用。")
                body_children.append(amounts)

        body = col(10 * S, *body_children)
        body.setFixedWidth(P(310))
        bottom_pad = P(5) if (has_lots and not self.expanded) else P(15)
        card = Box(bg, P(20), (P(19), P(15), P(19), bottom_pad))
        card.body().addWidget(body)
        self._set_card(card, opacity=look["opacity"] / 100.0)

    def _row_info(self, ident: str, now) -> dict:
        app = self.app
        s = Security.parse(ident)
        q = app.quote(ident)
        failed = app.failed(ident)
        status = status_text(q, failed, now)
        valid = q is not None and not failed and q.usable(now)
        pos, fees = app.position(ident)
        estimate = pos.evaluate(q, fees, now) if (valid and q is not None) else None
        pct = None
        if valid and q is not None and q.prev_close is not None and q.prev_close > 0:
            pct = (q.last - q.prev_close) / q.prev_close * 100
        return {"ident": ident, "s": s, "q": q, "status": status, "valid": valid,
                "estimate": estimate, "avg": pos.average(), "pct": pct, "pos": pos}

    def _watch_list(self, P, ink: str, muted: str, dark: bool, S: float) -> QWidget:
        """完整模式下的自选实时报价列表：同时展示所有自选并支持点击切换。"""
        app = self.app
        now = now_cn()
        fm = QFontMetrics(font(13 * S))
        rows: list[QWidget] = []
        for ident in app.watch:
            s = Security.parse(ident)
            q = app.quote(ident)
            valid = q is not None and not app.failed(ident) and q.usable(now)
            pct = None
            if valid and q is not None and q.prev_close is not None and q.prev_close > 0:
                pct = (q.last - q.prev_close) / q.prev_close * 100
            selected = ident == app.current
            alert_on = app.rule_for(ident) is not None
            name = fm.elidedText(app.display_name(ident), Qt.ElideRight, P(138 if alert_on else 150))
            price_text = show(q.last, s.digits) if (valid and q is not None) else "—"
            pct_text = show(pct, 2, signed=True) + "%" if pct is not None else "—"
            color = (RED if (pct is not None and pct > 0)
                     else GREEN if (pct is not None and pct < 0)
                     else (ink if valid else muted))
            name_lbl = lbl(name, 13 * S, ink if valid else muted, selected)
            if alert_on:
                name_part = row_center(4 * S, Dot(P(6), DARK_ORANGE), name_lbl)
            else:
                name_part = name_lbl
            price_lbl = lbl(price_text, 13 * S, color, True)
            price_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            pct_lbl = lbl(pct_text, 12 * S, color)
            pct_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            content = columns((-1, name_part), (P(66), price_lbl), (P(58), pct_lbl))
            content.setFixedHeight(P(24))
            if selected:
                row_bg = QColor(255, 255, 255, 34) if dark else QColor(230, 241, 254)
            else:
                row_bg = None
            tip = "切换到 " + app.display_name(ident)
            alert_txt = app.alert_text(ident)
            if alert_txt:
                tip += "（到价提醒：" + alert_txt + "）"
            rows.append(tap(content, lambda i=ident: self.app.switch_symbol(i),
                            pad=(P(6), P(2), P(6), P(2)), radius=P(6), bg=row_bg,
                            tooltip=tip))
        area = scroll_rows(rows, max_height=P(168), row_height=P(28))
        box = Box("#26FFFFFF" if dark else "#FFFFFF", P(8), (P(4), P(4), P(4), P(4)))
        box.body().addWidget(area)
        return box

    # ---------- 行为 ----------
    def toggle_expanded(self) -> None:
        self.expanded = not self.expanded
        self.draw()

    def exit_inspecting(self) -> None:
        self.inspecting = False
        self.draw()

    def toggle_topmost(self) -> None:
        self.topmost = not self.topmost
        visible = self.isVisible()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, self.topmost)
        if visible:
            self.show()
        self.draw()

    def _click_restore(self) -> None:
        if (self.isVisible() and self.page == "watch" and not self.inspecting
                and self.app.prefs.get("previous") is not None):
            self.app.toggle_discreet()

    # ---------- 事件：拖动 / 紧凑点击 / 右键 ----------
    def _install_events(self, root: QWidget) -> None:
        def walk(w: QWidget) -> None:
            for child in w.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
                if isinstance(child, INTERACTIVE):
                    continue
                child.installEventFilter(self)
                walk(child)

        root.installEventFilter(self)
        walk(root)

    def _ident_at(self, obj) -> str | None:
        w = obj if isinstance(obj, QWidget) else None
        while w is not None and w is not self:
            ident = w.property("ident")
            if ident:
                return str(ident)
            w = w.parentWidget()
        return None

    def eventFilter(self, obj, event) -> bool:
        et = event.type()
        if et == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._press_ident = self._ident_at(obj)
            self._drag_offset = self._press - self.frameGeometry().topLeft()
            self._dragging = False
            return True
        if et == QEvent.MouseMove and self._press is not None and (event.buttons() & Qt.LeftButton):
            cur = event.globalPosition().toPoint()
            if not self._dragging:
                if (cur - self._press).manhattanLength() < 3:
                    return True
                self._dragging = True
                self._click_timer.stop()
            self.move(cur - self._drag_offset)
            return True
        if et == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and self._press is not None:
            was_drag = self._dragging
            ident = getattr(self, "_press_ident", None)
            self._press = None
            self._press_ident = None
            self._drag_offset = None
            self._dragging = False
            self.keep_visible()
            self.app.save_position(self)
            if not was_drag and self._is_compact():
                if self.app.prefs.get("previous") is not None:
                    self._click_timer.start()
                elif ident and ident in self.app.watch and ident != self.app.current:
                    self.app.switch_symbol(ident)
            return True
        if et == QEvent.MouseButtonDblClick and event.button() == Qt.LeftButton:
            if self._is_compact():
                self._click_timer.stop()
                ident = getattr(self, "_press_ident", None) or self._ident_at(obj)
                self._press = None
                self._press_ident = None
                self._drag_offset = None
                if ident and ident in self.app.watch and ident != self.app.current:
                    self.app.prefs["current"] = ident
                    self.app.save()
                    self.expanded = False
                    if ident not in self.app.quotes:
                        self.app.next_due = now_cn()
                self.inspecting = True
                self.draw()
                return True
            return False
        if et == QEvent.ContextMenu:
            if self.page == "watch":
                self.app.open_options(0)
                return True
        return False

    def keyPressEvent(self, event) -> None:
        if self.app.handle_shortcut(event, self):
            event.accept()
            return
        if event.key() == Qt.Key_Escape and self.back is not None:
            self.back()
            event.accept()
            return
        super().keyPressEvent(event)
