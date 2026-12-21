"""浮窗主卡片：窗口壳、页面切换、拖动与点击交互。Watch 页渲染见 watch_view.py。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QCheckBox, QDateEdit, QLineEdit,
    QScrollArea, QSlider, QVBoxLayout, QWidget,
)

from app.core import Security, now_cn
from app.data.store import default_look
from app.ui.pages import PageMixin
from app.ui.watch_view import WatchViewMixin
from app.ui.widgets import LookupBridge, Tap

INTERACTIVE = (QAbstractButton, QLineEdit, QDateEdit, QCheckBox, QSlider, Tap, QScrollArea)


class TickerCard(WatchViewMixin, PageMixin, QWidget):
    def __init__(self, app):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.app = app
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("盯一下")
        self.page = "watch"
        self.inspecting = False
        self.expanded = False
        self.topmost = True
        self.back = None
        self._content: QWidget | None = None
        self._search = None
        self._update_value = None
        self._press: QPoint | None = None
        self._press_ident: str | None = None
        self._drag_offset: QPoint | None = None
        self._dragging = False
        self._purchase_index: int | None = None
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
        ident = self.app.current
        if ident is not None:
            sec = Security.parse(ident)
            if sec is not None and sec.future:
                return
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
        if self.page in ("holdings", "purchase", "fees") and self.app.current is not None:
            sec = Security.parse(self.app.current)
            if sec is not None and sec.future:
                self.page = "watch"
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
            self.draw_purchase(self._purchase_index)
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
            ident = self._press_ident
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
                ident = self._press_ident or self._ident_at(obj)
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
                ident = self._ident_at(obj)
                if ident and ident in self.app.watch and self._is_compact():
                    self._watch_menu(ident, event.globalPos(), with_options=True)
                else:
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
