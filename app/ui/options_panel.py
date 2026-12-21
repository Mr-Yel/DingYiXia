"""设置面板：浮窗外观 / 到价提醒 / 通用（对齐原版 Options.cs）。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractButton, QCheckBox, QFileDialog, QHBoxLayout, QLineEdit, QMessageBox,
    QSlider, QVBoxLayout, QWidget,
)

from app.core import AlertRule, Problem, Security, now_cn
from app.data import store
from app.ui.pages import note
from app.ui.theme import (
    BLUE, INK, MUTED, PAPER, RED, TAB_BG, Box, Divider, button, check,
    col, columns, field, font, lbl, pair, row,
)
from app.ui.widgets import Tap, input_row, scroll_rows, tap

PAPER_W = 310

SLIDER_QSS = """
QSlider { min-height: 18px; }
QSlider::groove:horizontal { height: 4px; background: #D5DAE2; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #D5DAE2; border-radius: 2px; }
QSlider::add-page:horizontal { background: #D5DAE2; border-radius: 2px; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -6px 0; border-radius: 8px;
    background: white; border: 1px solid #B7BFCA; }
QSlider::handle:horizontal:hover { border-color: #087DF1; }
"""


def set_note(label, text: str, color: str = MUTED) -> None:
    label.setStyleSheet(f"color: {color}; background: transparent;")
    label.setText(text)
    width = label.width() or PAPER_W
    label.setFixedHeight(0 if not text else int(label.heightForWidth(width)) + 2)


class OptionsPanel(QWidget):
    def __init__(self, app):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.app = app
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("盯一下设置")
        self.tab = 0
        self.update_rule = None
        self.alert_target: str | None = None
        self.alert_result: tuple[str, str] | None = None
        self._content: QWidget | None = None
        self._press: QPoint | None = None
        self._drag_offset: QPoint | None = None
        self._dragging = False
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

    # ---------- 渲染 ----------
    def draw(self) -> None:
        self.update_rule = None
        body_children: list[QWidget | None] = [self._header()]
        body_children.append(self._tab_content())
        body = col(16, *body_children)
        body.setFixedWidth(PAPER_W)
        card = Box(PAPER, 18, pad=(19, 19, 19, 19))
        card.body().addWidget(body)
        if self._content is not None:
            self._content.setParent(None)
            self._content.deleteLater()
        self._content = card
        card.setParent(self)
        self._layout.addWidget(card)
        self._layout.activate()
        self.setFixedSize(int(round(card.sizeHint().width())), int(round(card.sizeHint().height())))
        self.keep_visible()
        self._install_events(card)

    def _header(self) -> QWidget:
        def tab_button(label: str, index: int) -> QAbstractButton:
            active = self.tab == index
            b = button(label, lambda: self.show_tab(index), px=13, plain=True, pad=(7, 5))
            if active:
                b.setStyleSheet(
                    b.styleSheet().replace("background: transparent", "background: white")
                )
            return b

        tabs = Box(TAB_BG, 9, pad=(3, 3, 3, 3))
        tabs.body().addWidget(row(1, tab_button("浮窗外观", 0), tab_button("到价提醒", 1),
                                  tab_button("通用", 2)))
        return pair(tabs, button("完成", self.app.close_options))

    def show_tab(self, index: int) -> None:
        self.tab = index
        self.alert_result = None
        if index == 1 and self.alert_target not in self.app.watch:
            self.alert_target = self.app.current
        self.draw()

    def _tab_content(self) -> QWidget:
        if self.tab == 0:
            return self._appearance()
        if self.tab == 1:
            return self._alert()
        return self._general()

    # ---------- 浮窗外观 ----------
    def _appearance(self) -> QWidget:
        app = self.app
        if app.current is None:
            return note("请先选择一只股票。", PAPER_W)
        look = app.prefs["look"]

        def set_look(rebuild: bool = True, **changes) -> None:
            app.change_look(**changes)
            if rebuild:
                self.draw()

        def mode_btn(title: str, layout: str) -> QAbstractButton:
            b = button(title, lambda: set_look(layout=layout), px=13, plain=True, pad=(0, 6))
            if look["layout"] == layout:
                b.setStyleSheet(b.styleSheet().replace("background: transparent", "background: #0878EB")
                                .replace(f"color: {INK}", "color: white"))
            return b

        modes = Box(TAB_BG, 10, pad=(3, 3, 3, 3))
        modes.body().addWidget(columns((-1, mode_btn("完整", "full")),
                                      (-1, mode_btn("单行", "line")),
                                      (-1, mode_btn("迷你", "mini"))))

        def tile(name: str, kind: str) -> QWidget:
            selected = look["surface"] == kind
            plate = {
                "dark": "#D627303E",
                "clear": None,
                "light": "#C7FFFFFF",
            }.get(kind, "#E8F2F4F7")
            sample_ink = "#FFFFFF" if (kind == "dark" or (kind == "clear" and look["white"])) else INK
            sample_lbl = lbl("2.013", 12, sample_ink, True)
            sample_lbl.setAlignment(Qt.AlignCenter)
            sample = Box(plate, 6, pad=(5, 5, 5, 5))
            sample.body().addWidget(sample_lbl)
            frame = Box(("grad", QColor(172, 212, 232), QColor(214, 196, 238)), 10,
                        border=(BLUE, 2) if selected else None)
            frame.setFixedSize(69, 45)
            frame.body().setAlignment(Qt.AlignCenter)
            frame.body().addWidget(sample)
            title = lbl(name, 12, BLUE if selected else MUTED)
            title.setAlignment(Qt.AlignCenter)
            inner = col(4, frame, title)
            return tap(inner, lambda: set_look(surface=kind), pad=(0, 0, 0, 0), radius=8,
                       tooltip=name)

        tiles = columns((-1, tile("磨砂", "glass")), (-1, tile("浅雾", "light")),
                        (-1, tile("墨色", "dark")), (-1, tile("无底", "clear")))

        if look["layout"] == "full":
            hint: QWidget = note("显示完整行情、成本和持仓信息", PAPER_W)
        elif look["layout"] == "line":
            hint = check("在现价和成本价后显示个人涨跌幅", app.prefs["showReturn"],
                         on_change=app.set_show_return)
        else:
            text = ("单击现价恢复原外观，双击查看详情" if app.prefs.get("previous") is not None
                    else "双击查看详情，右键调节外观")
            hint = note(text, PAPER_W)

        def adjust(label: str, value: int, lo: int, hi: int, key: str) -> QWidget:
            percent = lbl(f"{value}%", 13, MUTED)
            percent.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            percent.setFixedWidth(48)
            slider = QSlider(Qt.Horizontal)
            slider.setRange(lo, hi)
            slider.setSingleStep(5)
            slider.setPageStep(10)
            slider.setTickInterval(5)
            slider.setValue(int(value))
            slider.setStyleSheet(SLIDER_QSS)
            slider.setToolTip(label)

            def changed(v: int) -> None:
                n = int(round(v))
                percent.setText(f"{n}%")
                app.change_look(**{key: n}, rebuild=False)

            slider.valueChanged.connect(changed)
            return columns((65, lbl(label, 13, INK)), (-1, slider), (48, percent))

        row_bottom = QWidget()
        bl = QHBoxLayout(row_bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        bl.addWidget(button("恢复默认", lambda: set_look(layout="full", surface="glass", scale=100,
                                                      opacity=100, white=False), plain=True))
        bl.addStretch(1)
        bl.addWidget(button("退出低调模式" if app.prefs.get("previous") is not None else "低调模式",
                            lambda: (app.toggle_discreet(), self.draw())))

        content = col(
            13,
            modes,
            hint,
            tiles,
            check("使用浅色文字", look["white"],
                  on_change=lambda v: set_look(white=v)) if look["surface"] == "clear" else None,
            Divider(),
            adjust("大小", look["scale"], 55, 150, "scale"),
            adjust("不透明度", look["opacity"], 10, 100, "opacity"),
            row_bottom,
        )
        content.setFixedWidth(PAPER_W)
        return content

    # ---------- 到价提醒 ----------
    def _select_alert_target(self, ident: str) -> None:
        self.alert_target = ident
        self.alert_result = None
        self.draw()

    def _alert(self) -> QWidget:
        app = self.app
        current = app.current
        if current is None:
            return note("先选择一只股票，再设置到价提醒。", PAPER_W)
        watch = app.watch
        if self.alert_target not in watch:
            self.alert_target = current
        target = self.alert_target
        s = Security.parse(target)
        children: list[QWidget | None] = []

        if len(watch) > 1:
            rows: list[QWidget] = []
            fm11 = QFontMetrics(font(11))
            for wid in watch:
                selected = wid == target
                summary = app.alert_text(wid)
                if summary:
                    short = summary.replace("上破 ", "上 ").replace("下破 ", "下 ")
                    summary = fm11.elidedText(short, Qt.ElideRight, 146)
                else:
                    summary = "未设提醒"
                name_lbl = lbl(app.display_name(wid), 13, INK, selected)
                sum_lbl = lbl(summary, 11, MUTED)
                sum_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                content = columns((-1, name_lbl), (150, sum_lbl))
                content.setFixedHeight(24)
                row_bg = QColor(230, 241, 254) if selected else None
                rows.append(tap(content, lambda i=wid: self._select_alert_target(i),
                                pad=(6, 2, 6, 2), radius=6, bg=row_bg,
                                tooltip="设置 " + app.display_name(wid) + " 的到价提醒"))
            area = scroll_rows(rows, max_height=140, row_height=28)
            box = Box("#FFFFFF", 8, pad=(4, 4, 4, 4))
            box.body().addWidget(area)
            children.append(box)

        mode = app.prefs.get("alertMode", "tray")

        def set_mode(value: str) -> None:
            app.set_alert_mode(value)
            self.draw()

        def mode_btn(title: str, value: str) -> QAbstractButton:
            b = button(title, lambda: set_mode(value), px=12, plain=True, pad=(0, 6))
            if mode == value:
                b.setStyleSheet(b.styleSheet().replace("background: transparent", "background: #0878EB")
                                .replace(f"color: {INK}", "color: white"))
            return b

        modes = Box(TAB_BG, 10, pad=(3, 3, 3, 3))
        modes.body().addWidget(columns((-1, mode_btn("托盘通知", "tray")),
                                       (-1, mode_btn("居中弹窗", "popup")),
                                       (-1, mode_btn("闪烁强提醒", "flash"))))
        mode_hint = {
            "tray": "现有方式：系统托盘通知 + 红点，不打断当前操作。",
            "popup": "屏幕居中置顶弹窗，必须点「知道了」才关闭。",
            "flash": "全屏红橙遮罩闪烁 + 居中弹窗，必须点「知道了」才关闭。",
        }[mode]

        high = field(hint="达到上限（元）")
        low = field(hint="达到下限（元）")
        result = note("", PAPER_W)
        latest = note("", PAPER_W)

        def fill() -> None:
            rule_raw = app.prefs["alerts"].get(target, {})
            high.setText(rule_raw.get("high", ""))
            low.setText(rule_raw.get("low", ""))
            latest.setText(app.prefs["latest"] if app.prefs["latest"] else "暂无触发记录")
            app.clear_unread()

        fill()
        if self.alert_result is not None:
            set_note(result, *self.alert_result)

        def on_triggered() -> None:
            self.alert_result = ("已触发提醒，请查看最近记录。", MUTED)
            self.draw()

        self.update_rule = on_triggered

        def commit(clear: bool) -> None:
            try:
                rule = AlertRule() if clear else AlertRule.parse(high.text(), low.text(), s)
                app.set_alert(target, rule)
            except Problem as exc:
                self.alert_result = (str(exc), RED)
                set_note(result, *self.alert_result)
                return
            self.alert_result = ("已关闭本代码的提醒。" if not rule.active
                                 else "已保存，从下一次有效报价开始检查。", MUTED)
            self.draw()

        submit = button("保存提醒", lambda: commit(False), primary=True)
        high.returnPressed.connect(lambda: commit(False))
        low.returnPressed.connect(lambda: commit(False))

        children += [
            lbl("提醒方式", 12, MUTED),
            modes,
            note(mode_hint, PAPER_W),
            Divider(),
            pair(lbl(app.display_name(target), 15, INK, True), note(target, 150)),
            input_row("达到上限（元）", high),
            input_row("达到下限（元）", low),
            note("可只填一项。交易时段内每个方向提醒一次，触发后自动清空。自选列表内的每个代码都会检查。", PAPER_W),
            pair(button("清空提醒", lambda: commit(True)), submit),
            result,
            Divider(),
            note("三档提醒都会记录最近触发并点亮托盘红点；托盘通知可能受系统设置影响。", PAPER_W),
            lbl("最近触发", 13, INK, True),
            latest,
        ]
        content = col(13, *children)
        content.setFixedWidth(PAPER_W)
        return content

    # ---------- 通用 ----------
    def _general(self) -> QWidget:
        app = self.app
        info = note("", PAPER_W)
        try:
            startup = check("登录 Windows 时打开盯一下", app.login_enabled())
            startup.setEnabled(True)
        except Exception:  # noqa: BLE001
            startup = check("登录 Windows 时打开盯一下", False)
            startup.setEnabled(False)
            info.setText("无法访问当前用户的启动项。")

        def toggle_login(checked: bool) -> None:
            try:
                app.set_login(checked)
                set_note(info, "")
            except Exception:  # noqa: BLE001
                startup.blockSignals(True)
                startup.setChecked(not checked)
                startup.blockSignals(False)
                set_note(info, "无法更改启动项，请检查系统设置。")

        startup.toggled.connect(toggle_login)

        shortcut = check("全局显示或隐藏浮窗　Ctrl + Alt + G", app.hotkey_registered)
        if not app.hotkey_registered and app.prefs.get("shortcut"):
            info.setText("快捷键被占用，请释放后重新开启。")

        def toggle_shortcut(checked: bool) -> None:
            app.set_shortcut_enabled(checked)
            shortcut.blockSignals(True)
            shortcut.setChecked(bool(app.hotkey_registered))
            shortcut.blockSignals(False)
            set_note(info, "快捷键被占用，请释放后重新开启。"
                     if (checked and not app.hotkey_registered) else "")

        shortcut.toggled.connect(toggle_shortcut)

        outcome = note("", PAPER_W)

        def backup(export: bool) -> None:
            if app.modal:
                return
            app.modal = True
            try:
                set_note(outcome, "", MUTED)
                file_filter = "盯一下持仓备份 (*.json)"
                if export:
                    default = str(Path.home() / f"盯一下-持仓-{now_cn():%Y%m%d}.json")
                    path, _ = QFileDialog.getSaveFileName(self, "导出备份", default, file_filter)
                    if not path:
                        return
                    count = store.export_backup(app.prefs, Path(path))
                    set_note(outcome, f"已导出 {count} 个代码的持仓设置。")
                else:
                    path, _ = QFileDialog.getOpenFileName(self, "导入备份", str(Path.home()), file_filter)
                    if not path:
                        return
                    items = store.import_backup(Path(path), now_cn())
                    overwritten = sum(1 for k in items if k in app.prefs["holdings"])
                    codes = "、".join(sorted(items)[:8]) + ("…" if len(items) > 8 else "")
                    message = (f"导入 {len(items)} 个代码的持仓设置？其中 {overwritten} 个同代码的记录和费率会被覆盖，"
                               f"其他代码保持不变。\n{codes}")
                    if QMessageBox.question(self, "确认导入", message,
                                            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                        return
                    for key, settings in items.items():
                        app.prefs["holdings"][key] = store.settings_to_json(settings)
                    app.save()
                    if app.current is not None:
                        app.card.draw()
                    set_note(outcome, "已导入，切换到相应代码即可查看。")
            except ValueError as exc:
                set_note(outcome, str(exc), RED)
            except Exception:  # noqa: BLE001
                set_note(outcome, "操作失败，请检查备份格式或文件访问权限。", RED)
            finally:
                app.modal = False

        content = col(
            13,
            startup,
            shortcut,
            info,
            Divider(),
            lbl("本机持仓", 14, INK, True),
            row(10, button("导出备份…", lambda: backup(True)),
                button("导入备份…", lambda: backup(False))),
            outcome,
            note("与原版 Peek 共用 JSON 备份格式。备份包含买入记录和费率，未加密，请妥善保管。", PAPER_W),
            Divider(),
            lbl("盯一下 1.0.0", 14, INK, True),
            note("持仓保存在本机。查询时向行情服务发送代码，报价可能延迟。净盈亏按可卖持仓估算，实际费用以交割单为准。", PAPER_W),
        )
        content.setFixedWidth(PAPER_W)
        return content

    # ---------- 窗口行为 ----------
    def keep_visible(self) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        x = max(area.left(), min(self.x(), max(area.left(), area.right() - self.width())))
        y = max(area.top(), min(self.y(), max(area.top(), area.bottom() - self.height())))
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)

    def _install_events(self, root: QWidget) -> None:
        interactive = (QAbstractButton, QLineEdit, QCheckBox, QSlider, Tap)

        def walk(w: QWidget) -> None:
            for child in w.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
                if isinstance(child, interactive):
                    continue
                child.installEventFilter(self)
                walk(child)

        root.installEventFilter(self)
        walk(root)

    def eventFilter(self, obj, event) -> bool:
        et = event.type()
        if et == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._drag_offset = self._press - self.frameGeometry().topLeft()
            self._dragging = False
            return True
        if et == QEvent.MouseMove and self._press is not None and (event.buttons() & Qt.LeftButton):
            cur = event.globalPosition().toPoint()
            if not self._dragging:
                if (cur - self._press).manhattanLength() < 3:
                    return True
                self._dragging = True
            self.move(cur - self._drag_offset)
            return True
        if et == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and self._press is not None:
            self._press = None
            self._drag_offset = None
            self._dragging = False
            self.keep_visible()
            return True
        return False

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.app.close_options()
            event.accept()
            return
        if self.app.handle_shortcut(event, self):
            event.accept()
            return
        super().keyPressEvent(event)

