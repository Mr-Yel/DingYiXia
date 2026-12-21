"""到价提醒弹窗：居中确认弹窗与全屏闪烁强提醒。"""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from app.core import Quote, Security, show
from app.ui.theme import (
    INK, MUTED, RED, Box, Divider, button, col, lbl, pair, row,
)


class AlertPopup(QWidget):
    """置顶提醒窗。flash=True 时铺满屏幕并闪烁红橙遮罩。"""

    acknowledged = Signal()

    def __init__(self, ident: str, name: str, security: Security,
                 quote: Quote, hit: str, flash: bool = False):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("盯一下 · 到价提醒")
        self._flash = flash
        self._phase = 0
        self._acked = False
        self._timer: QTimer | None = None

        body_w = 320
        badge = lbl("!", 18, "#FFFFFF", True)
        badge.setAlignment(Qt.AlignCenter)
        badge.setFixedSize(32, 32)
        badge.setStyleSheet("color: #FFFFFF; background: #DC3545; border-radius: 16px;")
        header = pair(row(8, badge, lbl("到价提醒", 15, RED, True)),
                      lbl(f"{quote.time:%m-%d %H:%M:%S}", 11, MUTED))
        title = col(3, lbl(name, 19, INK, True), lbl(ident, 12, MUTED))
        hit_label = lbl(hit, 20, RED, True, wrap=True)
        hit_label.setFixedWidth(body_w)
        price = pair(lbl("现价", 13, MUTED),
                     lbl(show(quote.last, security.digits), 20, INK, True))
        tip = lbl("行情快照触发的提醒，仅供参考。", 12, MUTED, wrap=True)
        tip.setFixedWidth(body_w)
        ack = button("知道了", self._acknowledge, px=14, primary=True, pad=(0, 8))
        ack.setFixedWidth(body_w)
        ack.setFixedHeight(38)

        content = col(12, header, title, hit_label, price, tip, Divider(), ack)
        content.setFixedWidth(body_w)
        card = Box("#FFFFFF", 16, pad=(22, 20, 22, 20), border=(RED, 2))
        card.body().addWidget(content)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self._area = self._screen_area()
        if flash:
            self.setGeometry(self._area)
            lay.addStretch(1)
            middle = QHBoxLayout()
            middle.setContentsMargins(0, 0, 0, 0)
            middle.addStretch(1)
            middle.addWidget(card)
            middle.addStretch(1)
            lay.addLayout(middle)
            lay.addStretch(1)
            self._timer = QTimer(self)
            self._timer.setInterval(420)
            self._timer.timeout.connect(self._tick)
            self._timer.start()
        else:
            lay.addWidget(card)
            lay.activate()
            self.setFixedSize(self.sizeHint())
            rect = QRect(0, 0, self.width(), self.height())
            rect.moveCenter(self._area.center())
            self.move(rect.topLeft())
        self.setFocusPolicy(Qt.StrongFocus)
        ack.setDefault(True)

    @staticmethod
    def _screen_area() -> QRect:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        return screen.geometry() if screen is not None else QRect(0, 0, 1280, 720)

    def _tick(self) -> None:
        self._phase ^= 1
        self.update()

    def paintEvent(self, _event) -> None:
        if not self._flash:
            return
        p = QPainter(self)
        if self._phase:
            color = QColor(220, 53, 69, 105)
        else:
            color = QColor(232, 145, 45, 45)
        p.fillRect(self.rect(), color)
        p.end()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def _acknowledge(self) -> None:
        if self._acked:
            return
        self._acked = True
        if self._timer is not None:
            self._timer.stop()
        self.acknowledged.emit()

    def force_close(self) -> None:
        self._acked = True
        if self._timer is not None:
            self._timer.stop()
        self.close()

    def closeEvent(self, event) -> None:
        if not self._acked:
            event.ignore()
            return
        if self._timer is not None:
            self._timer.stop()
        super().closeEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._acknowledge()
            event.accept()
            return
        event.accept()

    def mousePressEvent(self, event) -> None:
        event.accept()
