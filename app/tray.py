"""系统托盘：图标、未读红点与右键菜单。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from app.ui import icons


class TrayMixin:
    """托盘相关方法（由 DingApp 混入）。"""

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
        self.tray.setToolTip("盯一下 · 单击显示或隐藏，右键打开菜单")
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
        menu.addAction("退出盯一下", self.quit)

    def _tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.Trigger:
            self.toggle()

    def update_tray(self) -> None:
        unread = bool(self.prefs.get("unread"))
        self.tray.setIcon(self._tray_icon(unread))
        self.tray.setToolTip("盯一下 · 有到价提醒，右键查看" if unread
                             else "盯一下 · 单击显示或隐藏，右键打开菜单")
