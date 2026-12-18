"""一眼 · 自选 — 入口。运行：python main.py 或 pythonw main.py"""
from __future__ import annotations

import sys

from PySide6.QtGui import QFont
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

SERVER_NAME = "Peek.YiYan.Python.Instance"


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("一眼")
    f = QFont()
    f.setFamilies(["Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei"])
    f.setPixelSize(13)
    app.setFont(f)

    # 单实例：再次启动时通知已运行的实例显示浮窗，然后自己退出
    probe = QLocalSocket()
    probe.connectToServer(SERVER_NAME)
    if probe.waitForConnected(300):
        probe.write(b"show")
        probe.waitForBytesWritten(300)
        probe.disconnectFromServer()
        return 0
    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer()
    server.listen(SERVER_NAME)

    from app.controller import PeekApp
    try:
        controller = PeekApp(app)
    except ValueError as exc:
        from store import settings_path
        QMessageBox.warning(None, "一眼", f"读取本地设置失败，已保留原文件。\n{settings_path()}\n{exc}")
        return 1

    def on_connection() -> None:
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            conn.waitForReadyRead(100)
            conn.readAll()
            conn.disconnectFromServer()
            controller.reveal()

    server.newConnection.connect(on_connection)
    app._controller = controller  # 防止被回收
    app._server = server
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
