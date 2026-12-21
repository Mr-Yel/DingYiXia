"""卡片内页面：切换代码、持仓、买入表单、费率表单（对齐原版 Editor.cs）。"""
from __future__ import annotations

import threading
from datetime import timedelta
from decimal import Decimal

from PySide6.QtCore import QDate, QTimer
from PySide6.QtWidgets import (
    QDateEdit, QLabel, QMenu, QMessageBox, QWidget,
)

import app.core as core
from app.core import Problem, Security, now_cn, raw, show
from app.data import quotes
from app.ui import icons
from app.ui.theme import (
    INK, MUTED, PAPER, RED, SOFT, Box, Divider, FitText, button, check, col,
    columns, field, field_qss, font, lbl, pair, row,
)
from app.ui.widgets import input_row, record_line, scroll_rows, stat, stat_text, tap


def note(text: str, width: float, color: str = MUTED, px: float = 12) -> QLabel:
    w = lbl(text, px, color, wrap=True)
    w.setFixedWidth(int(round(width)))
    w.setFixedHeight(int(w.heightForWidth(int(round(width)))) + 2)
    return w


def error_label(width: int) -> QLabel:
    w = lbl("", 12, RED, wrap=True)
    w.setFixedWidth(width)
    w.setFixedHeight(0)
    return w


def set_error(label: QLabel, text: str) -> None:
    label.setText(text)
    width = label.width()
    label.setFixedHeight(0 if not text else int(label.heightForWidth(width)) + 2)


class PageMixin:
    # ================= 切换代码 / 欢迎页 =================
    def _stop_lookup(self) -> None:
        st = getattr(self, "_search", None)
        if st and st.get("stop") is not None:
            st["stop"].set()
        self._search = None

    def draw_search(self) -> None:
        app = self.app
        self._stop_lookup()
        first = app.current is None
        body_w = 310
        input_edit = field("", 17, 12, "股票、ETF 或股指期货代码", height=39)
        result_box = Box(SOFT, 10, pad=(11, 11, 11, 11))
        result_box.setMinimumHeight(68)
        confirm = button("开始盯盘" if first else "切换", self._search_confirm, primary=True)
        confirm.setEnabled(False)
        self._search = {
            "gen": 0, "input": input_edit, "result_box": result_box,
            "confirm": confirm, "preview": None, "stop": None, "first": first,
        }
        input_edit.textChanged.connect(lambda _t: self._search_text_changed())
        input_edit.returnPressed.connect(self._search_confirm)
        self._search_show_note("支持沪深 A 股、ETF、北交所股票，以及 IF/IH/IC/IM 股指期货合约（如 IF2703）")

        if first:
            icon = QLabel()
            icon.setPixmap(icons.app_pixmap(42))
            icon.setFixedSize(42, 42)
            title = row(9, icon, lbl("欢迎使用盯一下", 18, INK, True))
            right = icons.IconButton(icons.CLOSE, "退出盯一下", app.quit, INK)
        else:
            title = lbl("切换股票代码", 17, INK, True)
            right = button("取消", self.go_watch, plain=True)
        header = pair(title, right)

        recent = None
        if not first and app.watch:
            ids = list(app.watch)
            rows: list[QWidget] = []
            for ident in ids:
                sec = Security.parse(ident)
                current = ident == app.current
                mark = f"{ident} · 当前" if current else f"{ident}  ↖"
                content = pair(lbl(app.display_name(ident), 13, INK), lbl(mark, 12, MUTED))
                content.setFixedHeight(24)
                pick = tap(content, lambda code=sec.code: input_edit.setText(code),
                           right_click=lambda pos, i=ident: self._watch_menu(i, pos),
                           tooltip="点击填入代码" + ("" if current else "并预览切换"))
                remove = icons.IconButton(
                    icons.CLOSE, "从自选移除（持仓记录保留）",
                    lambda i=ident: self.app.remove_watch(i), MUTED, size=16)
                rows.append(pair(pick, remove))
            head = lbl(f"自选列表（{len(rows)}）", 12, MUTED)
            if len(rows) > 6:
                recent = col(3, head, scroll_rows(rows, max_height=180, row_height=30))
            else:
                recent = col(3, head, *rows)

        body = col(
            14,
            header,
            note("输入股票、ETF 或股指期货代码，再核对名称。期货仅支持行情与提醒，数据仅保存在这台电脑上。", body_w) if first else None,
            col(5, lbl("证券代码", 12, MUTED), input_edit),
            result_box,
            recent,
            pair(note("右键托盘图标可打开设置" if first else "每个代码的持仓单独保存", 200), confirm),
        )
        body.setFixedWidth(int(body_w))
        card = Box(PAPER, 18, pad=(19, 19, 19, 19))
        card.body().addWidget(body)
        self._set_card(card, opacity=1.0)
        QTimer.singleShot(0, input_edit.setFocus)

    def _watch_menu(self, ident: str, pos, with_options: bool = False) -> None:
        menu = QMenu(self)
        menu.addAction("从自选移除（持仓记录保留）", lambda: self.app.remove_watch(ident))
        if with_options:
            menu.addSeparator()
            menu.addAction("浮窗外观…", lambda: self.app.open_options(0))
        menu.exec(pos)

    def _search_set_content(self, widget: QWidget) -> None:
        st = self._search
        if st is None:
            return
        lay = st["result_box"].body()
        while lay.count():
            item = lay.takeAt(0)
            old = item.widget()
            if old is not None:
                old.setParent(None)
                old.deleteLater()
        lay.addWidget(widget)

    def _search_show_note(self, text: str) -> None:
        self._search_set_content(note(text, 288))

    def _search_show_preview(self, q: core.Quote) -> None:
        s = q.security
        top = pair(lbl(q.name, 15, INK, True), lbl(show(q.last, s.digits), 18, INK, True))
        bottom = pair(lbl(s.id, 12, MUTED), lbl(f"{q.source} · {q.time:%m-%d %H:%M:%S}", 11, MUTED))
        self._search_set_content(col(4, top, bottom))

    def _search_show_failure(self) -> None:
        self._search_set_content(
            pair(note("暂无有效报价，请核对代码或网络。", 195), button("重试", self._search_requery, plain=True))
        )

    def _search_requery(self) -> None:
        st = self._search
        if st is None:
            return
        text = st["input"].text()
        st["input"].setText(text + " ")  # 触发 textChanged 重新查询
        st["input"].setText(text)

    def _search_text_changed(self) -> None:
        st = self._search
        if st is None or self.page != "search":
            return
        st["gen"] += 1
        gen = st["gen"]
        if st.get("stop") is not None:
            st["stop"].set()
            st["stop"] = None
        st["preview"] = None
        st["confirm"].setEnabled(False)
        text = st["input"].text()
        target = Security.parse(text)
        first = st["first"]
        if target is None or (not first and target.id == self.app.current):
            if target is not None:
                msg = "正在查看 " + self.app.display_name(self.app.current)
            elif not text.strip():
                msg = "支持股票、ETF 及 IF/IH/IC/IM 股指期货合约"
            elif len(text.strip()) < 6:
                msg = "请输入完整代码（股票 6 位，期货如 IF2703）"
            else:
                msg = "请核对代码和交易所，暂不支持该格式"
            self._search_show_note(msg)
            return
        self._search_show_note("正在查询…")
        stop = threading.Event()
        st["stop"] = stop

        def work() -> None:
            if stop.wait(0.3):
                return
            while not stop.is_set():
                try:
                    result: object = quotes.fetch_quote(target)
                except Exception as exc:  # noqa: BLE001
                    result = exc
                if stop.is_set():
                    return
                self._bridge.found.emit(gen, target.id, result)
                if isinstance(result, Exception):
                    return
                if stop.wait(5.0):
                    return

        threading.Thread(target=work, daemon=True).start()

    def _search_found(self, gen: int, target_id: str, result: object) -> None:
        st = self._search
        if st is None or st["gen"] != gen or self.page != "search":
            return
        if isinstance(result, core.Quote) and result.usable(now_cn()):
            st["preview"] = result
            st["confirm"].setEnabled(True)
            self._search_show_preview(result)
        else:
            st["preview"] = None
            st["confirm"].setEnabled(False)
            self._search_show_failure()

    def _search_confirm(self) -> None:
        st = self._search
        if st is None:
            return
        q = st["preview"]
        if q is None or not q.usable(now_cn()):
            self._search_requery()
            return
        self.app.commit_search(q)

    # ================= 持仓页 =================
    def draw_holdings(self) -> None:
        app = self.app
        self._stop_lookup()
        ident = app.current
        if ident is None:
            self.go_search()
            return
        s = Security.parse(ident)
        pos, _fees = app.position(ident)
        pos_error = app.position_error(ident)
        lots = pos.lots
        body_w = 400

        def total_value():
            if pos.shares == 0:
                return Decimal("0.00")
            q = app.quote(ident)
            now = now_cn()
            if q is None or app.failed(ident) or not q.usable(now):
                return None
            if any(l.date > core.day_int(q.time) for l in lots):
                return None
            return core.cents(q.last * Decimal(pos.shares))

        def money(v) -> str:
            return "—" if v is None else "¥" + show(v)

        value_label = FitText(money(total_value()), 17, INK, True)
        self._update_value = lambda: value_label.set_text(money(total_value()))

        avg = pos.average()
        summary = Box(SOFT, 14, pad=(14, 14, 14, 14))
        summary.body().addWidget(col(
            12,
            pair(lbl(app.display_name(ident), 14, INK, True), lbl(ident, 12, MUTED)),
            columns(
                (-1, stat_text("持仓份额" if s.fund else "持仓股数", show(Decimal(pos.shares), 0))),
                (-1, stat_text("含费成本价", show(avg, 3) if avg is not None else "—")),
                (-1.25, stat("总市值（元）", value_label)),
            ),
        ))

        cfg_label = "交易设置" if s.fund else "手续费"
        head = pair(lbl("当前持仓", 17, INK, True),
                    row(12, button(cfg_label, self.show_fees, plain=True),
                        button("完成", self.go_watch)))
        actions = pair(
            row(8, lbl("买入记录", 14, INK, True), lbl(f"{len(lots)} 笔", 12, MUTED)),
            button("＋ 新增买入", lambda: self.show_purchase(None), primary=True),
        )

        warning = (note("持仓记录无法解析，已忽略：" + pos_error, body_w, RED)
                   if pos_error else None)
        if lots:
            order = sorted(range(len(lots)), key=lambda i: (lots[i].date, i), reverse=True)
            rows: list[QWidget] = []
            for i in order:
                lot = lots[i]
                day = f"{str(lot.date)[:4]}-{str(lot.date)[4:6]}-{str(lot.date)[6:]}"
                fee_text = "自动估算" if lot.actual_fee is None else "¥" + show(lot.actual_fee)
                line = record_line(day, show(lot.price, s.digits), show(Decimal(lot.shares), 0),
                                   show(lot.gross), INK)
                rows.append(tap(line, lambda idx=i: self.show_purchase(idx),
                                pad=(0, 0, 0, 0), radius=0,
                                tooltip="编辑买入 · 实扣买入费 " + fee_text))
            header_line = record_line("买入日期", "成交价", "份额" if s.fund else "股数", "成交金额", MUTED)
            table = Box("#FFFFFF", 8, pad=(7, 7, 7, 7))
            table.body().addWidget(col(2, header_line, scroll_rows(rows)))
            content = col(15, head, warning, summary, actions, table)
        else:
            empty = Box("#FFFFFF", 10, pad=(18, 18, 18, 18))
            empty.body().addWidget(note("暂无持仓", 364))
            content = col(15, head, warning, summary, actions, empty)

        content.setFixedWidth(int(body_w))
        card = Box(PAPER, 18, pad=(19, 19, 19, 19))
        card.body().addWidget(content)
        self._set_card(card, opacity=1.0)

    # ================= 买入表单 =================
    def draw_purchase(self, index: int | None) -> None:
        app = self.app
        self._stop_lookup()
        ident = app.current
        if ident is None:
            self.go_search()
            return
        s = Security.parse(ident)
        pos, _fees = app.position(ident)
        lots = pos.lots
        settings = app.settings_for(ident)
        if index is not None and not 0 <= index < len(lots):
            self.show_holdings()
            return
        lot = lots[index] if index is not None else None
        body_w = 355
        if lot is not None:
            ds = str(lot.date)
            qdate = QDate(int(ds[:4]), int(ds[4:6]), int(ds[6:]))
        else:
            base = now_cn()
            while not core.trading_date(base):
                base -= timedelta(days=1)
            qdate = QDate(base.year, base.month, base.day)

        date_edit = QDateEdit(qdate)
        date_edit.setCalendarPopup(True)
        date_edit.setDisplayFormat("yyyy-MM-dd")
        date_edit.setMaximumDate(QDate.currentDate())
        date_edit.setFont(font(14))
        date_edit.setStyleSheet(field_qss(14) + "QDateEdit::drop-down { border: none; width: 22px; }")
        date_edit.setMinimumHeight(32)
        date_edit.setToolTip("买入日期")

        price_edit = field(raw(lot.price) if lot else "", 14, 16, "成交价")
        qty_edit = field(str(lot.shares) if lot else "", 14, 12, "数量")
        fee_edit = field(raw(lot.actual_fee) if lot else "", 14, 16, "实扣买入费")
        error = error_label(int(body_w))
        total_label = lbl("—", 15, INK, True)

        def calc_total() -> None:
            p = core.number(price_edit.text().strip())
            qtext = qty_edit.text().strip()
            if p is not None and Decimal(0) < p <= Decimal(10000) and qtext.isdigit():
                n = int(qtext)
                if 0 < n <= 1000000000:
                    total_label.setText("¥" + show(core.cents(p * Decimal(n))))
                    return
            total_label.setText("—")

        price_edit.textChanged.connect(lambda _t: calc_total())
        qty_edit.textChanged.connect(lambda _t: calc_total())
        calc_total()

        def commit(delete: bool = False) -> None:
            set_error(error, "")
            try:
                if delete:
                    if index is None:
                        return
                    if QMessageBox.question(self, "盯一下", "从持仓中移除这笔记录？",
                                            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                        return
                    updated = settings.changing(lots, index, None)
                else:
                    price_text = price_edit.text().strip()
                    qty_text = qty_edit.text().strip()
                    fee_text = fee_edit.text().strip()
                    if not price_text or not qty_text:
                        raise Problem("请核对成交价和正整数数量。")
                    line = f"{date_edit.date().toString('yyyyMMdd')} {price_text} {qty_text}"
                    if fee_text:
                        line += f" {fee_text}"
                    updated = settings.changing(lots, index, line)
                app.apply_settings(ident, updated)
            except Problem as exc:
                set_error(error, str(exc))
                return
            self.show_holdings()

        price_edit.returnPressed.connect(lambda: commit(False))
        qty_edit.returnPressed.connect(lambda: commit(False))
        fee_edit.returnPressed.connect(lambda: commit(False))

        remove_btn = (button("移除记录", lambda: commit(True), plain=True, color=RED)
                      if lot is not None else lbl("", 13, INK))
        bottom = pair(remove_btn, row(10, button("取消", self.show_holdings),
                                      button("保存", lambda: commit(False), primary=True)))
        body = col(
            14,
            lbl("编辑买入" if lot is not None else "新增买入", 17, INK, True),
            input_row("买入日期", date_edit),
            input_row("成交价（元）", price_edit),
            input_row(("剩余数量" if lot is not None else "买入数量") + f"（{s.unit}）", qty_edit),
            pair(lbl("成交金额", 13, INK), total_label),
            Divider(),
            input_row("实扣买入费（元）", fee_edit),
            note("选填，留空时按手续费设置估算。", body_w),
            error,
            bottom,
        )
        body.setFixedWidth(int(body_w))
        card = Box(PAPER, 18, pad=(19, 19, 19, 19))
        card.body().addWidget(body)
        self._set_card(card, opacity=1.0)
        QTimer.singleShot(0, price_edit.setFocus)

    # ================= 费率表单 =================
    def draw_fees(self) -> None:
        app = self.app
        self._stop_lookup()
        ident = app.current
        if ident is None:
            self.go_search()
            return
        s = Security.parse(ident)
        settings = app.settings_for(ident)
        body_w = 355
        rate_edit = field(settings.rate, 14, 16, "每万元佣金")
        min_edit = field(settings.minimum, 14, 16, "单笔费用")
        can_set = s.fund
        same = check("支持当日买卖（T+0）", settings.same_day is True)
        error = error_label(int(body_w))

        def save() -> None:
            set_error(error, "")
            next_settings = app.settings_for(ident)
            next_settings.rate = rate_edit.text().strip()
            next_settings.minimum = min_edit.text().strip()
            if can_set:
                next_settings.same_day = True if same.isChecked() else None
            try:
                app.apply_settings(ident, next_settings)
            except Problem as exc:
                set_error(error, str(exc))
                return
            self.show_holdings()

        rate_edit.returnPressed.connect(save)
        min_edit.returnPressed.connect(save)
        body = col(
            14,
            lbl("交易设置" if can_set else "手续费", 17, INK, True),
            input_row("每笔估算或最低（元）", min_edit),
            input_row("每万元佣金（选填）", rate_edit),
            note("单笔费用留空按 5 元计算。未填佣金费率时，按固定金额估算。", body_w),
            same if can_set else None,
            note("仅在确认该 ETF 支持当日卖出时开启。", body_w) if can_set else None,
            note("另估算双向过户费 0.01‰ 和卖出印花税 0.5‰。", body_w) if not s.fund else None,
            note("已填写的实扣买入费优先使用。卖出按一笔估算。", body_w),
            error,
            pair(lbl("", 13, INK), row(10, button("取消", self.show_holdings),
                                       button("保存", save, primary=True))),
        )
        body.setFixedWidth(int(body_w))
        card = Box(PAPER, 18, pad=(19, 19, 19, 19))
        card.body().addWidget(body)
        self._set_card(card, opacity=1.0)
        QTimer.singleShot(0, min_edit.setFocus)

