"""配色、字体与基础控件构造（对齐原版 Windows 版 UI.cs / Theme.xaml）。"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter
from PySide6.QtWidgets import (
    QAbstractButton, QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

INK = "#222731"
MUTED = "#68717F"
BLUE = "#0878EB"
RED = "#DC3545"
GREEN = "#089C72"
DARK_ORANGE = "#E8912D"
SOFT = "#E6F1FE"
PAPER = "#F6F7F9"
TAB_BG = "#E6E9EF"
DARK_MUTED = "#C4CCD8"
DIVIDER_RGBA = (130, 139, 151, 33)
FIELD_BORDER = "#CFD6DF"
FIELD_FOCUS = "#087DF1"
FIELD_INK = "#182233"

FONT_FAMILIES = ["Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei"]


def font(px: int, bold: bool = False) -> QFont:
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPixelSize(max(1, int(round(px))))
    f.setWeight(QFont.DemiBold if bold else QFont.Normal)
    return f


def lbl(text: str, px: float, color: str = INK, bold: bool = False, wrap: bool = False) -> QLabel:
    w = QLabel(text)
    w.setFont(font(px, bold))
    w.setStyleSheet(f"color: {color}; background: transparent;")
    w.setWordWrap(wrap)
    w.setTextInteractionFlags(Qt.NoTextInteraction)
    if wrap:
        w.setAlignment(Qt.AlignLeft | Qt.AlignTop)
    return w


class FitText(QWidget):
    """原版 Viewbox 的降级适配：文字过宽时等比缩小，不放大。"""

    def __init__(self, text: str, px: float, color: str = INK, bold: bool = True,
                 align: Qt.AlignmentFlag = Qt.AlignLeft, parent=None):
        super().__init__(parent)
        self._text = text
        self._font = font(px, bold)
        self._color = QColor(color)
        self._align = align
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(1)
        fm = QFontMetricsF(self._font)
        self.setFixedHeight(int(round(fm.height() + 1)))

    def sizeHint(self) -> QSize:
        fm = QFontMetricsF(self._font)
        return QSize(int(fm.horizontalAdvance(self._text)) + 1, int(round(fm.height() + 1)))

    def minimumSizeHint(self) -> QSize:
        return QSize(1, self.sizeHint().height())

    def set_text(self, text: str) -> None:
        self._text = text
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.TextAntialiasing)
        fm = QFontMetricsF(self._font)
        natural = fm.horizontalAdvance(self._text)
        available = max(1.0, float(self.width()))
        scale = min(1.0, available / natural) if natural > 0 else 1.0
        p.setFont(self._font)
        p.setPen(self._color)
        h = fm.height()
        x = 0.0
        if self._align & Qt.AlignRight:
            x = (available - natural * scale)
        elif self._align & Qt.AlignHCenter:
            x = (available - natural * scale) / 2
        p.translate(x, (self.height() - h * scale) / 2)
        p.scale(scale, scale)
        p.drawText(0.0, fm.ascent(), self._text)
        p.end()


class Box(QFrame):
    """圆角底盒：纯色 / 渐变 / 可选描边（对应原版 UI.Box）。"""

    def __init__(self, bg=None, radius: float = 0, pad: tuple[float, float, float, float] | None = None,
                 border: tuple[str, float] | None = None, border_radius: float | None = None,
                 parent=None):
        super().__init__(parent)
        self._bg = bg                    # 字符串颜色、QColor 或 ("grad", c1, c2)
        self._radius = radius
        self._border = border            # (color, width)
        self._border_radius = border_radius
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(*(pad or (0, 0, 0, 0)))
        self._layout.setSpacing(0)
        self.setAttribute(Qt.WA_TranslucentBackground)

    def body(self) -> QVBoxLayout:
        return self._layout

    def paintEvent(self, _event) -> None:
        if not self._bg and not self._border:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self._border_radius if self._border_radius is not None else self._radius
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5) if self._border else QRectF(self.rect())
        if self._bg:
            if isinstance(self._bg, tuple) and self._bg and self._bg[0] == "grad":
                g = QLinearGradient(rect.topRight(), rect.bottomLeft())
                g.setColorAt(0.0, QColor(self._bg[1]))
                g.setColorAt(1.0, QColor(self._bg[2]))
                p.setBrush(g)
            else:
                p.setBrush(QColor(self._bg))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(rect, r, r)
        if self._border:
            color, width = self._border
            p.setBrush(Qt.NoBrush)
            p.setPen(QColor(color))
            pen = p.pen()
            pen.setWidthF(width)
            p.setPen(pen)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(width / 2, width / 2, -width / 2, -width / 2), r, r)
        p.end()


class Divider(QWidget):
    def __init__(self, height: int = 1, parent=None):
        super().__init__(parent)
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        c = QColor(*DIVIDER_RGBA)
        p.fillRect(self.rect(), c)
        p.end()


def row(gap: float, *children) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(int(round(gap)))
    for c in children:
        if c is not None:
            lay.addWidget(c)
    lay.addStretch(1)
    return w


def row_center(gap: float, *children) -> QWidget:
    w = row(gap, *children)
    w.layout().setAlignment(Qt.AlignVCenter)
    return w


def col(gap: float, *children) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(int(round(gap)))
    for c in children:
        if c is not None:
            lay.addWidget(c)
    return w


def columns(*specs) -> QWidget:
    """按原版 Columns 布局：正数=固定宽，0=自适应，负数=按权重拉伸。"""
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    for width, child in specs:
        if child is None:
            continue
        if width > 0:
            child.setFixedWidth(int(round(width)))
            lay.addWidget(child)
        elif width < 0:
            lay.addWidget(child, int(round(-width)))
        else:
            lay.addWidget(child)
    return w


def pair(left: QWidget, right: QWidget) -> QWidget:
    return columns((-1, left), (0, right))


def stretch_centered(inner: QWidget) -> QWidget:
    """水平居中放置（原版 HorizontalAlignment=Center）。"""
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addStretch(1)
    lay.addWidget(inner)
    lay.addStretch(1)
    return w


def right_aligned(inner: QWidget) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addStretch(1)
    lay.addWidget(inner)
    return w


def btn_qss(font_px: float, primary: bool = False, plain: bool = False, dark: bool = False,
            radius: float = 7, pad: tuple[float, float] | None = None) -> str:
    pad_x, pad_y = pad if pad else ((3, 3) if plain else (11, 6))
    bg = BLUE if primary else ("transparent" if plain else ("rgba(255,255,255,40)" if dark else "rgba(14,32,56,16)"))
    fg = "#FFFFFF" if primary else ("#FFFFFF" if dark else INK)
    hover = "rgba(0,120,232,32)" if not primary else "rgba(255,255,255,24)"
    pressed = "rgba(0,30,68,39)" if not primary else "rgba(0,0,0,32)"
    return f"""
    QPushButton {{
        background: {bg}; color: {fg}; border: none; border-radius: {radius}px;
        padding: {pad_y}px {pad_x}px; font-size: {font_px}px; text-align: center;
    }}
    QPushButton:hover {{ background: {hover}; }}
    QPushButton:pressed {{ background: {pressed}; }}
    QPushButton:disabled {{ background: {("rgba(8,120,235,90)" if primary else "rgba(14,32,56,10)")};
        color: {("rgba(255,255,255,180)" if primary else "rgba(34,39,49,110)")}; }}
    """


def button(text: str, click, px: float = 13, primary: bool = False, plain: bool = False,
           dark: bool = False, pad: tuple[float, float] | None = None,
           radius: float = 7, color: str | None = None) -> QPushButton:
    b = QPushButton(text)
    b.setFont(font(px))
    b.setCursor(Qt.PointingHandCursor)
    b.setStyleSheet(btn_qss(px, primary=primary, plain=plain, dark=dark, radius=radius, pad=pad))
    if color:
        b.setStyleSheet(b.styleSheet() + f"QPushButton {{ color: {color}; }}")
    b.clicked.connect(lambda _=False: click())
    return b


def field_qss(px: float = 14, radius: float = 7, pad: tuple[float, float] = (9, 5)) -> str:
    pad_x, pad_y = pad
    return f"""
    QLineEdit, QDateEdit {{
        background: white; color: {FIELD_INK}; border: 1px solid {FIELD_BORDER};
        border-radius: {radius}px; padding: {pad_y}px {pad_x}px; font-size: {px}px;
        selection-background-color: {BLUE}; selection-color: white;
    }}
    QLineEdit:focus, QDateEdit:focus {{ border: 1px solid {FIELD_FOCUS}; }}
    """


def field(value: str = "", px: float = 14, max_len: int = 16, hint: str = "",
          height: float | None = None) -> QLineEdit:
    e = QLineEdit(value)
    e.setMaxLength(max_len)
    e.setFont(font(px))
    e.setStyleSheet(field_qss(px))
    e.setToolTip(hint)
    e.setAccessibleName(hint)
    if height:
        e.setFixedHeight(int(round(height)))
    else:
        e.setMinimumHeight(int(round(32 * px / 14)))
    return e


def check(label: str, value: bool, on_change=None, px: float = 13) -> QCheckBox:
    c = QCheckBox(label)
    c.setChecked(value)
    c.setFont(font(px))
    c.setStyleSheet(f"QCheckBox {{ color: {INK}; spacing: 6px; }}")
    c.setCursor(Qt.PointingHandCursor)
    if on_change is not None:
        c.toggled.connect(lambda v: on_change(bool(v)))
    return c


def borderless(w: QWidget) -> QWidget:
    w.setStyleSheet("background: transparent;")
    return w
