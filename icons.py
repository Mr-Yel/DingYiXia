"""矢量图标：解析原版 WPF 的 SVG path 几何字符串并用 QPainter 绘制。"""
from __future__ import annotations

import math
import re

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QPushButton, QWidget

# 原版 UI.cs 的图标几何（18x18 视口）
CLOSE = "M4,4 L14,14 M4,14 L14,4"
SLIDERS = ("M2,4 H5 M9,4 H16 M2,9 H10 M14,9 H16 M2,14 H4 M8,14 H16 "
           "M5,4 A2,2 0 1 0 9,4 A2,2 0 1 0 5,4 "
           "M10,9 A2,2 0 1 0 14,9 A2,2 0 1 0 10,9 "
           "M4,14 A2,2 0 1 0 8,14 A2,2 0 1 0 4,14")
SEARCH = "M2,7 A5,5 0 1 0 12,7 A5,5 0 1 0 2,7 M11,11 L16,16"
PIN = "M5,2 H13 L12,7 L15,11 H3 L6,7 Z M9,11 V16"
HALF = "M9,2 A7,7 0 1 1 9,16 A7,7 0 1 1 9,2 M9,2 V16 A7,7 0 0 1 9,2"
REFRESH = "M15,7 A6,6 0 1 0 15,11 M15,2 V7 H10"
EYE = "M1,9 Q9,0 17,9 Q9,18 1,9 Z M7,9 A2,2 0 1 0 11,9 A2,2 0 1 0 7,9"
CLOSED_EYE = "M1,6 Q9,15 17,6 M4,9 L2,11 M7,11 L6,13 M11,11 L12,13 M14,9 L16,11"
BACK_SMALL = "M2,2 L7,7 M2,7 H7 V2 M16,16 L11,11 M11,16 V11 H16"
CHEVRON_DOWN = "M4,7 L9,12 L14,7"
CHEVRON_UP = "M4,11 L9,6 L14,11"

_TOKEN = re.compile(r"[MLHVQAZ]|-?\d+(?:\.\d+)?")


def _arc(path: QPainterPath, x1: float, y1: float, rx: float, ry: float,
         rot: float, large: int, sweep: int, x2: float, y2: float) -> None:
    if rx == 0 or ry == 0:
        path.lineTo(x2, y2)
        return
    phi = math.radians(rot)
    cosphi, sinphi = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p = cosphi * dx + sinphi * dy
    y1p = -sinphi * dx + cosphi * dy
    rx, ry = abs(rx), abs(ry)
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx *= s
        ry *= s
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    coef = math.sqrt(max(0.0, num) / den) if den else 0.0
    if large == sweep:
        coef = -coef
    cxp = coef * rx * y1p / ry
    cyp = -coef * ry * x1p / rx
    cx = cosphi * cxp - sinphi * cyp + (x1 + x2) / 2
    cy = sinphi * cxp + cosphi * cyp + (y1 + y2) / 2

    def angle(ux: float, uy: float, vx: float, vy: float) -> float:
        dot = ux * vx + uy * vy
        ln = math.hypot(ux, uy) * math.hypot(vx, vy)
        a = math.acos(max(-1.0, min(1.0, dot / ln))) if ln else 0.0
        return -a if ux * vy - uy * vx < 0 else a

    theta = angle(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    delta = angle((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and delta > 0:
        delta -= 2 * math.pi
    elif sweep and delta < 0:
        delta += 2 * math.pi
    segs = max(1, int(math.ceil(abs(delta) / (math.pi / 2))))
    step = delta / segs
    k = 4.0 / 3.0 * math.tan(step / 4)

    def tr(px: float, py: float) -> tuple[float, float]:
        return cosphi * px - sinphi * py + cx, sinphi * px + cosphi * py + cy

    for i in range(segs):
        a1 = theta + i * step
        a2 = a1 + step
        p1x, p1y = math.cos(a1) * rx, math.sin(a1) * ry
        p2x, p2y = math.cos(a2) * rx, math.sin(a2) * ry
        c1 = tr(p1x - k * p1y, p1y + k * p1x)
        c2 = tr(p2x + k * p2y, p2y - k * p2x)
        end = tr(p2x, p2y)
        path.cubicTo(c1[0], c1[1], c2[0], c2[1], end[0], end[1])


def parse_icon(d: str) -> QPainterPath:
    """解析绝对坐标的 M/L/H/V/Q/A/Z 路径（覆盖原版全部图标）。"""
    tokens = _TOKEN.findall(d)
    path = QPainterPath()
    i, cx, cy, cmd = 0, 0.0, 0.0, ""

    def n() -> float:
        nonlocal i
        v = float(tokens[i])
        i += 1
        return v

    while i < len(tokens):
        if tokens[i] in "MLHVQAZ":
            cmd = tokens[i]
            i += 1
            if cmd == "Z":
                path.closeSubpath()
                continue
        if cmd == "M":
            cx, cy = n(), n()
            path.moveTo(cx, cy)
            cmd = "L"
        elif cmd == "L":
            cx, cy = n(), n()
            path.lineTo(cx, cy)
        elif cmd == "H":
            cx = n()
            path.lineTo(cx, cy)
        elif cmd == "V":
            cy = n()
            path.lineTo(cx, cy)
        elif cmd == "Q":
            qx, qy, nx, ny = n(), n(), n(), n()
            path.quadTo(qx, qy, nx, ny)
            cx, cy = nx, ny
        elif cmd == "A":
            rx, ry, rot = n(), n(), n()
            large, sweep = int(n()), int(n())
            nx, ny = n(), n()
            _arc(path, cx, cy, rx, ry, rot, large, sweep, nx, ny)
            cx, cy = nx, ny
    return path


class Glyph(QWidget):
    """非交互图标（放在按钮内容里或仅作展示）。"""

    def __init__(self, geometry: str, color: str, size: int = 18, fill: bool = False,
                 stroke: float = 1.45, parent=None):
        super().__init__(parent)
        self._path = parse_icon(geometry)
        self._color = QColor(color)
        self._fill = fill
        self._stroke = stroke
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self.width() / 18.0
        p.scale(s, s)
        pen = QPen(self._color, self._stroke)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(self._color if self._fill else Qt.NoBrush)
        p.drawPath(self._path)


class IconButton(QPushButton):
    """按原版几何绘制 18x18（按缩放系数放大）的图标按钮。"""

    def __init__(self, geometry: str, hint: str, click, color: str,
                 fill: bool = False, size: int = 18, stroke: float = 1.45,
                 parent=None):
        super().__init__(parent)
        self._path = parse_icon(geometry)
        self._color = QColor(color)
        self._fill = fill
        self._size = size
        self._stroke = stroke
        self.setToolTip(hint)
        self.setAccessibleName(hint)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(size, size)
        self.setFlat(True)
        self.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0; }")
        self.clicked.connect(lambda _=False: click())

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.isDown() or self.underMouse():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 120, 232, 40 if self.underMouse() else 0))
            p.setBrush(QColor(0, 120, 232, 32) if not self.isDown() else QColor(0, 30, 68, 39))
            p.drawRoundedRect(self.rect(), 4, 4)
        p.scale(self.width() / 18.0, self.height() / 18.0)
        pen = QPen(self._color, self._stroke)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(self._color if self._fill else Qt.NoBrush)
        p.drawPath(self._path)
        p.end()


def app_pixmap(size: int = 64) -> QPixmap:
    """程序图标：深色圆角底 + 环形圆点（与托盘图标一致）。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#1f2430"))
    m = size * 0.055
    p.drawRoundedRect(QRectF(m, m, size - 2 * m, size - 2 * m), size * 0.22, size * 0.22)
    p.setBrush(QColor("#f5f7fa"))
    for i in range(8):
        a = i * math.pi / 4
        p.drawEllipse(QPointF(size / 2 + math.cos(a) * size * 0.265,
                              size / 2 + math.sin(a) * size * 0.265),
                      size * 0.062, size * 0.062)
    p.drawEllipse(QPointF(size / 2, size / 2), size * 0.118, size * 0.118)
    p.end()
    return pm
