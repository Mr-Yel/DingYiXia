"""可复用的小控件与辅助函数。"""
from __future__ import annotations

from decimal import Decimal

from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from theme import INK, MUTED, FitText, columns, lbl


def raw(value: Decimal | None) -> str:
    """数字转无多余零的字符串（对应原版 Raw）。"""
    if value is None:
        return ""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


class Tap(QFrame):
    """可点击块：带原版按钮式的悬停/按下叠加层。"""

    clicked = Signal()
    right_clicked = Signal(QPoint)

    def __init__(self, radius: float = 7, bg: str | None = None, hover: bool = True, parent=None):
        super().__init__(parent)
        self._radius = radius
        self._bg = bg
        self._hover_on = hover
        self._over = False
        self._down = False
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setCursor(Qt.PointingHandCursor)

    def enterEvent(self, _event) -> None:
        self._over = True
        self.update()

    def leaveEvent(self, _event) -> None:
        self._over = self._down = False
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._down = True
            self.update()
            event.accept()
        elif event.button() == Qt.RightButton:
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._down:
            self._down = False
            self.update()
            if self.rect().contains(event.position().toPoint()):
                self.clicked.emit()
            event.accept()
        elif event.button() == Qt.RightButton:
            self.right_clicked.emit(event.globalPosition().toPoint())
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        if not (self._bg or (self._hover_on and (self._over or self._down))):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        if self._bg:
            p.setBrush(QColor(self._bg))
            p.drawRoundedRect(self.rect(), self._radius, self._radius)
        if self._over and self._hover_on:
            p.setBrush(QColor(0, 120, 232, 32))
            p.drawRoundedRect(self.rect(), self._radius, self._radius)
        if self._down:
            p.setBrush(QColor(0, 30, 68, 39))
            p.drawRoundedRect(self.rect(), self._radius, self._radius)
        p.end()


def tap(content: QWidget, click, right_click=None, pad: tuple[float, float, float, float] = (3, 3, 3, 3),
        radius: float = 7, tooltip: str | None = None, hover: bool = True, bg=None) -> Tap:
    t = Tap(radius=radius, hover=hover, bg=bg)
    # 子控件不拦截鼠标，点击与拖动都落在 Tap 本身
    content.setAttribute(Qt.WA_TransparentForMouseEvents)
    for child in content.findChildren(QWidget):
        child.setAttribute(Qt.WA_TransparentForMouseEvents)
    lay = QVBoxLayout(t)
    lay.setContentsMargins(*(int(round(v)) for v in pad))
    lay.setSpacing(0)
    lay.addWidget(content)
    t.clicked.connect(lambda: click())
    if right_click is not None:
        t.right_clicked.connect(right_click)
    if tooltip:
        t.setToolTip(tooltip)
    return t


class LookupBridge(QObject):
    found = Signal(int, str, object)


def record_line(day: str, price: str, qty: str, amount: str, color: str = INK) -> QWidget:
    """原版持仓表格行：列宽 94 / 75 / 80 / 110，高度 32。"""
    w = columns(
        (94, FitText(day, 13, color, False)),
        (75, FitText(price, 13, color, False)),
        (80, FitText(qty, 13, color, False)),
        (110, FitText(amount, 13, color, False)),
    )
    w.setFixedHeight(32)
    return w


def input_row(label: str, widget: QWidget) -> QWidget:
    """左标签 + 右侧 165 宽输入框（原版 InputRow）。"""
    return columns((-1, lbl(label, 13, INK)), (165, widget))


def stat(label: str, value_widget: QWidget) -> QWidget:
    from theme import col
    return col(4, lbl(label, 12, MUTED), value_widget)


def stat_text(label: str, value: str, size: float = 17) -> QWidget:
    return stat(label, FitText(value, size, INK, True))


def scroll_rows(rows: list[QWidget], max_height: float = 240, row_height: float = 32) -> QWidget:
    """纵向滚动列表（白底行），高度随行数增长，最多 max_height。"""
    from PySide6.QtWidgets import QScrollArea
    inner = QWidget()
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    for r in rows:
        lay.addWidget(r)
    lay.addStretch(1)
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(inner)
    area.setFrameShape(QFrame.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    area.setStyleSheet(
        "QScrollArea { background: transparent; border: none; }"
        "QScrollArea > QWidget > QWidget { background: transparent; }"
        "QScrollBar:vertical { width: 6px; background: transparent; margin: 0; }"
        "QScrollBar::handle:vertical { background: rgba(104,113,127,110); border-radius: 3px; min-height: 20px; }"
        "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
    )
    area.viewport().setAutoFillBackground(False)
    area.setFixedHeight(int(min(len(rows) * row_height, max_height)))
    return area


def hline_row(left: QWidget, right: QWidget) -> QWidget:
    """左右两端对齐。"""
    from theme import pair
    return pair(left, right)
