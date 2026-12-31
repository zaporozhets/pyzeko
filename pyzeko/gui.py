"""PyQt6 user interface for pyzeko."""

from __future__ import annotations

import re
import sys

from PyQt6.QtCore import QDate, QSettings, Qt, QTimer
from PyQt6.QtGui import QAction, QActionGroup, QColor, QFont, QGuiApplication, QKeySequence
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QCompleter,
    QDateEdit,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from . import i18n, report
from .engine import ZekoError, bit_hex, bit_map, bits, determine, interpret
from .typeinfo import decode_type
from .zcs import ZCS, parse_key, parse_vin, vin_check
from .zst import Row, get_table, list_tables, zdate, zdate_to_ym

MONO = QFont("Monospace")
MONO.setStyleHint(QFont.StyleHint.TypeWriter)
BIG = QFont(MONO)
BIG.setPointSize(13)
BIG.setBold(True)
GREY = QColor(140, 140, 140)
RED = "color:#c0392b"
GREEN = "color:#1e8449"


def _item(text: str, tip: str = "") -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if tip:
        it.setToolTip(tip)
    return it


def _row_tip(r: Row) -> str:
    tip = f"GM {r.gm}  SA {r.sa}  VN {r.vn}  flag {r.flag}\n"
    if i18n.get_language() == "en" and i18n.desc(r) != r.description:
        tip += f"German original: {r.comment}\n"
    else:
        tip += f"{r.comment}\n"
    return tip + f"(table line {r.lineno})"


def _asw_tip(asw: list[str]) -> str:
    lines = []
    for kw in asw:
        info = i18n.asw_info(kw)
        if info:
            lines.append(f"{kw}: {info['name']} – {info['info']}")
    return "\n".join(lines)


def _type_html(tr: Row) -> str:
    rows = "".join(f"<tr><td><b>{k}</b>&nbsp;&nbsp;</td><td>{v}</td></tr>"
                   for k, v in decode_type(tr).lines())
    return f"<table>{rows}</table>"


class CheckTable(QTableWidget):
    """Table of rows with a checkbox in column 0; remembers checked keys."""

    COLS = ["Code", "ASW keywords", "Description", "Validity"]

    def __init__(self, on_change):
        super().__init__(0, len(self.COLS))
        self.setHorizontalHeaderLabels(self.COLS)
        self.verticalHeader().hide()
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setAlternatingRowColors(True)
        h = self.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.setColumnWidth(1, 170)
        self.checked: list[str] = []
        self._on_change = on_change
        self._filling = False
        self.itemChanged.connect(self._changed)

    def fill(self, rows: list[Row]) -> None:
        self._filling = True
        rows = [r for r in rows if r.key in self.checked] + \
               [r for r in rows if r.key not in self.checked]
        self.setRowCount(0)
        self.setRowCount(len(rows))
        for i, r in enumerate(rows):
            c = _item(r.key, _row_tip(r))
            c.setFlags(c.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            c.setCheckState(Qt.CheckState.Checked if r.key in self.checked else Qt.CheckState.Unchecked)
            cells = [c, _item(" ".join(r.asw)), _item(i18n.desc(r)), _item(r.date_label())]
            dead = r.flag == "0" or r.is_zero
            for col, cell in enumerate(cells):
                if dead:
                    cell.setForeground(GREY)
                if col:
                    tip = _row_tip(r) + ("\nno coding effect" if dead else "")
                    if col == 1 and r.asw:
                        tip = _asw_tip(r.asw) + "\n\n" + tip
                    cell.setToolTip(tip)
                self.setItem(i, col, cell)
        self._filling = False

    def _changed(self, item: QTableWidgetItem) -> None:
        if self._filling or item.column() != 0:
            return
        key = item.text()
        if item.checkState() == Qt.CheckState.Checked and key not in self.checked:
            self.checked.append(key)
        elif item.checkState() != Qt.CheckState.Checked and key in self.checked:
            self.checked.remove(key)
        self._on_change()

    def set_checked(self, keys: list[str]) -> None:
        self.checked = list(dict.fromkeys(keys))
        self._filling = True
        for i in range(self.rowCount()):
            it = self.item(i, 0)
            it.setCheckState(Qt.CheckState.Checked if it.text() in self.checked else Qt.CheckState.Unchecked)
        self._filling = False

    def apply_filter(self, text: str) -> None:
        t = text.strip().lower()
        for i in range(self.rowCount()):
            hay = " ".join(self.item(i, c).text().lower() for c in range(4))
            self.setRowHidden(i, bool(t) and t not in hay)


def key_box(title: str) -> tuple[QGroupBox, list[QLabel]]:
    box = QGroupBox(title)
    g = QGridLayout(box)
    labels = []
    for n, name in enumerate(["C1  GM", "C2  SA", "C3  VN"]):
        g.addWidget(QLabel(name), n, 0)
        lab = QLabel("–")
        lab.setFont(BIG)
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        g.addWidget(lab, n, 1)
        btn = QPushButton("Copy")
        btn.setFixedWidth(60)
        btn.clicked.connect(lambda _=False, lb=lab: QGuiApplication.clipboard().setText(lb.text()))
        g.addWidget(btn, n, 2)
        labels.append(lab)
    g.setColumnStretch(1, 1)
    return box, labels


# ----------------------------------------------------------------------------

class DetermineTab(QWidget):
    def __init__(self, main: MainWindow):
        super().__init__()
        self.main = main
        self.result = None
        self.report_text = ""
        self._timer = QTimer(self, singleShot=True, interval=60, timeout=self.recompute)

        self.date = QDateEdit(QDate(2000, 1, 1))
        self.date.setDisplayFormat("MM/yyyy")
        self.date.setDateRange(QDate(1980, 1, 1), QDate(2049, 12, 1))
        self.date.dateChanged.connect(self.refresh_lists)

        self.type_combo = QComboBox()
        self.type_combo.setEditable(True)
        self.type_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.type_combo.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.type_combo.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.type_combo.currentIndexChanged.connect(self.schedule)
        self.type_combo.setMinimumWidth(420)

        self.vin = QLineEdit()
        self.vin.setPlaceholderText("optional, 17 characters")
        self.vin.setMaxLength(18)
        self.vin_check = QLabel("")
        self.vin.textChanged.connect(self.schedule)

        self.codes = QLineEdit()
        self.codes.setPlaceholderText("paste SA/LA list, e.g. 302 411 534 S540A …  then press Enter")
        self.codes.returnPressed.connect(self.add_codes)

        form = QFormLayout()
        form.addRow("Production date", self.date)
        form.addRow("Type", self.type_combo)
        self.type_details = QLabel("")
        self.type_details.setTextFormat(Qt.TextFormat.RichText)
        form.addRow("", self.type_details)
        vin_row = QHBoxLayout()
        vin_row.addWidget(self.vin)
        vin_row.addWidget(self.vin_check)
        form.addRow("VIN", vin_row)
        form.addRow("Add SA/LA codes", self.codes)

        self.sa_table = CheckTable(self.schedule)
        self.sa_filter = QLineEdit(placeholderText="filter SA/LA…")
        self.sa_filter.textChanged.connect(self.sa_table.apply_filter)
        sa_box = QGroupBox("Optional / country codes (SA/LA)")
        v = QVBoxLayout(sa_box)
        v.addWidget(self.sa_filter)
        v.addWidget(self.sa_table)

        self.sup_table = CheckTable(self.schedule)
        self.sup_filter = QLineEdit(placeholderText="filter supplements…")
        self.sup_filter.textChanged.connect(self.sup_table.apply_filter)
        sup_box = QGroupBox("Supplements (measures, retrofits, E-words)")
        v = QVBoxLayout(sup_box)
        v.addWidget(self.sup_filter)
        v.addWidget(self.sup_table)

        keys, self.key_labels = key_box("Coding key (ZCS)")
        self.trace = QPlainTextEdit(readOnly=True)
        self.trace.setFont(MONO)
        self.trace.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(keys)
        rv.addWidget(self.trace, 1)

        lists = QSplitter(Qt.Orientation.Vertical)
        lists.addWidget(sa_box)
        lists.addWidget(sup_box)
        lists.setSizes([500, 260])
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addLayout(form)
        lv.addWidget(lists, 1)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([700, 560])
        lay = QVBoxLayout(self)
        lay.addWidget(split)

    # --------------------------------------------------------------
    def prod(self) -> tuple[int, int]:
        d = self.date.date()
        return d.year(), d.month()

    def table_changed(self) -> None:
        self.refresh_lists()

    def refresh_lists(self) -> None:
        t = self.main.table
        if t is None:
            return
        y, m = self.prod()
        res = t.resolve(zdate(y, m))
        cur = self.current_type()
        self.type_combo.blockSignals(True)
        self.type_combo.clear()
        for r in sorted(res.types(), key=lambda r: r.key):
            self.type_combo.addItem(f"{r.key}  {i18n.desc(r)}   ({' '.join(r.asw)})", r.key)
        i = self.type_combo.findData(cur)
        self.type_combo.setCurrentIndex(i if i >= 0 else 0)
        self.type_combo.blockSignals(False)
        self.sa_table.fill(sorted(res.salas(), key=lambda r: r.key))
        self.sup_table.fill(res.supplements())
        self.sa_table.apply_filter(self.sa_filter.text())
        self.sup_table.apply_filter(self.sup_filter.text())
        self.schedule()

    def current_type(self) -> str | None:
        d = self.type_combo.currentData()
        if d:
            return d
        txt = self.type_combo.currentText().strip().split()
        return txt[0].upper() if txt else None

    def add_codes(self) -> None:
        found = []
        for tok in re.split(r"[\s,;]+", self.codes.text().upper()):
            m = re.fullmatch(r"[SL]?(\d{3,4}|[0-9]{2}[0-9A-Z]{2})A?", tok)
            if m:
                c = m.group(1)
                found.append(c.zfill(4))
        self.sa_table.set_checked(self.sa_table.checked + found)
        self.codes.clear()
        self.schedule()

    def schedule(self, *_):
        self._timer.start()

    def recompute(self) -> None:
        t = self.main.table
        if t is None:
            return
        vin = None
        self.vin_check.setText("")
        if self.vin.text().strip():
            try:
                vin, c = parse_vin(self.vin.text())
                exp = vin_check(vin)
                if c is None:
                    self.vin_check.setText(f"check: <b>{exp}</b>")
                elif c == exp:
                    self.vin_check.setText(f"<span style='{GREEN}'>check {c} ✔</span>")
                else:
                    self.vin_check.setText(f"<span style='{RED}'>check {c} ✘ (expected {exp})</span>")
            except ValueError as ex:
                self.vin_check.setText(f"<span style='{RED}'>{ex}</span>")
        tk = self.current_type()
        if not tk:
            return
        y, m = self.prod()
        try:
            d = determine(t, y, m, tk, self.sa_table.checked, self.sup_table.checked)
        except ZekoError as ex:
            self.result = None
            for lab in self.key_labels:
                lab.setText("–")
            self.trace.setPlainText(f"ERROR: {ex}")
            return
        self.result = d
        self.vin_value = vin
        info = decode_type(d.type_row)
        self.type_details.setText(f"<i>{info.summary()}</i>")
        self.type_details.setToolTip(_type_html(d.type_row))
        for lab, txt in zip(self.key_labels, d.zcs.formatted(), strict=True):
            lab.setText(txt)
        self.report_text = report.determination_report(t, d, vin)
        self.trace.setPlainText(self.report_text)

    def load_from(self, it, table) -> None:
        if it.type_row is None:
            return
        if it.date_from is not None:
            y, m = zdate_to_ym(it.date_from)
            self.date.setDate(QDate(y, m, 1))
        self.sa_table.checked = [x.row.key for x in it.matches if x.role == "SA/LA"]
        self.sup_table.checked = [x.row.key for x in it.matches if x.role == "Supplement"]
        self.refresh_lists()
        i = self.type_combo.findData(it.type_row.key)
        if i >= 0:
            self.type_combo.setCurrentIndex(i)
        self.schedule()


# ----------------------------------------------------------------------------

class InterpretTab(QWidget):
    def __init__(self, main: MainWindow):
        super().__init__()
        self.main = main
        self.result = None
        self.zcs = None
        self.vin_value = None
        self.report_text = ""
        self._timer = QTimer(self, singleShot=True, interval=150, timeout=self.recompute)

        grid = QGridLayout()
        self.inputs, self.states = [], []
        for n, (_which, label, ph) in enumerate([
                ("C1", "C1  GM", "53410000-W"), ("C2", "C2  SA", "00000A000C00C4C0-S"),
                ("C3", "C3  VN", "0000002445-U")]):
            e = QLineEdit()
            e.setFont(BIG)
            e.setPlaceholderText(ph)
            e.textChanged.connect(lambda *_: self._timer.start())
            st = QLabel("")
            grid.addWidget(QLabel(label), n, 0)
            grid.addWidget(e, n, 1)
            grid.addWidget(st, n, 2)
            self.inputs.append(e)
            self.states.append(st)
        self.vin = QLineEdit(placeholderText="optional VIN (17 characters)")
        self.vin.textChanged.connect(lambda *_: self._timer.start())
        self.vin_state = QLabel("")
        grid.addWidget(QLabel("VIN"), 3, 0)
        grid.addWidget(self.vin, 3, 1)
        grid.addWidget(self.vin_state, 3, 2)
        grid.setColumnStretch(1, 1)

        paste = QPushButton("Paste from clipboard")
        paste.setToolTip("Finds GM/SA/VN keys and a VIN in any pasted text (e.g. scanner output)")
        paste.clicked.connect(self.paste)
        to_det = QPushButton("Open in Determine →")
        to_det.clicked.connect(self.open_in_determine)
        clear = QPushButton("Clear")
        clear.clicked.connect(lambda: [w.clear() for w in self.inputs + [self.vin]])
        btns = QHBoxLayout()
        btns.addWidget(paste)
        btns.addWidget(clear)
        btns.addStretch(1)
        btns.addWidget(to_det)

        self.summary = QLabel("")
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.matches = QTableWidget(0, 6)
        self.matches.setHorizontalHeaderLabels(
            ["Kind", "Code", "ASW keywords", "Description", "Validity", "Bits explained"])
        self.matches.verticalHeader().hide()
        self.matches.setAlternatingRowColors(True)
        self.matches.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        h = self.matches.horizontalHeader()
        for c in (0, 1, 4):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.matches.setColumnWidth(2, 180)

        self.bitmap = QTableWidget(0, 5)
        self.bitmap.setHorizontalHeaderLabels(["Key", "Bit mask", "Keyword(s)", "Meaning", "Source"])
        self.bitmap.verticalHeader().hide()
        self.bitmap.setAlternatingRowColors(True)
        self.bitmap.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        h = self.bitmap.horizontalHeader()
        for c in (0, 1, 4):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.bitmap.setColumnWidth(2, 200)
        self.bitmap.setFont(QFont(MONO.family(), self.font().pointSize()))

        self.type_info = QLabel("")
        self.type_info.setTextFormat(Qt.TextFormat.RichText)
        self.type_info.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.type_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.type_info.setMargin(8)

        self.lower = QTabWidget()
        self.lower.addTab(self.matches, "Options")
        self.lower.addTab(self.bitmap, "Bit map")
        self.lower.addTab(self.type_info, "Type details")

        lay = QVBoxLayout(self)
        lay.addLayout(grid)
        lay.addLayout(btns)
        lay.addWidget(self.summary)
        lay.addWidget(self.lower, 1)

    def table_changed(self) -> None:
        self.recompute()

    def paste(self) -> None:
        text = QGuiApplication.clipboard().text().upper()
        found = {}
        for which, n in (("C1", 8), ("C2", 16), ("C3", 10)):
            m = re.search(rf"(?<![0-9A-F])([0-9A-F]{{{n}}})\s*-?\s*([0-9A-Z])(?![0-9A-Z])", text)
            if m:
                found[which] = f"{m.group(1)}-{m.group(2)}"
        for i, which in enumerate(("C1", "C2", "C3")):
            if which in found:
                self.inputs[i].setText(found[which])
        mv = re.search(r"\b([A-HJ-NPR-Z0-9]{17})\b", text)
        if mv:
            self.vin.setText(mv.group(1))
        if not found:
            QMessageBox.information(self, "Paste", "No GM/SA/VN keys found in the clipboard text.")

    def recompute(self) -> None:
        t = self.main.table
        keys = []
        ok = True
        for e, st, which in zip(self.inputs, self.states, ("C1", "C2", "C3"), strict=True):
            st.setText("")
            if not e.text().strip():
                ok = False
                continue
            try:
                k = parse_key(which, e.text())
            except ValueError as ex:
                st.setText(f"<span style='{RED}'>{ex}</span>")
                ok = False
                continue
            if not k.given:
                st.setText(f"check char: <b>{k.expected}</b>")
            elif k.ok:
                st.setText(f"<span style='{GREEN}'>check {k.check} ✔</span>")
            else:
                st.setText(f"<span style='{RED}'>check {k.check} ✘ (expected {k.expected})</span>")
            keys.append(k)
        self.vin_value = None
        self.vin_state.setText("")
        if self.vin.text().strip():
            try:
                vin, c = parse_vin(self.vin.text())
                exp = vin_check(vin)
                self.vin_value = vin
                if c is None:
                    self.vin_state.setText(f"check: <b>{exp}</b>")
                else:
                    self.vin_state.setText(
                        f"<span style='{GREEN}'>check {c} ✔</span>" if c == exp else
                        f"<span style='{RED}'>check {c} ✘ (expected {exp})</span>")
            except ValueError as ex:
                self.vin_state.setText(f"<span style='{RED}'>{ex}</span>")
        if not ok or t is None:
            self.result = None
            self.matches.setRowCount(0)
            self.bitmap.setRowCount(0)
            self.type_info.setText("")
            self.summary.setText("Enter all three keys (check characters optional).")
            return
        self.zcs = ZCS(keys[0].hex, keys[1].hex, keys[2].hex)
        it = interpret(t, self.zcs)
        self.result = it
        self.report_text = report.interpretation_report(t, it, self.vin_value)
        self.show_result(it)
        self.show_bits(t, it)

    def show_result(self, it) -> None:
        parts = []
        if it.type_row:
            tr = it.type_row
            parts.append(f"<b>Type {tr.key}</b> – {i18n.desc(tr)} &nbsp; <i>{' '.join(tr.asw)}</i>"
                         f"<br>{decode_type(tr).summary()}")
            others = [k for k in it.type_candidates if k != tr.key]
            if others:
                parts.append(f"other types with this GM code: {', '.join(others)}")
            parts.append(f"<b>Production date (inferred):</b> {it.date_range_label()}")
            if it.gvn:
                parts.append(f"GVN: {it.gvn.date_label()} – {i18n.desc(it.gvn)}")
        else:
            parts.append(f"<span style='{RED}'><b>Type not identified.</b> "
                         f"{' '.join(it.notes)}</span>")
        un = [f"SA {bit_hex(b, 16)}" for b in bits(it.unexplained_sa, 16)]
        un += [f"VN {bit_hex(b, 10)}" for b in bits(it.unexplained_vn, 10)]
        if it.unexplained_gm.strip("0"):
            un.append(f"GM digits {it.unexplained_gm}")
        if un:
            parts.append(f"<span style='{RED}'>Bits not explained at this date: "
                         + ", ".join(un) + "</span>")
        elif it.type_row:
            parts.append(f"<span style='{GREEN}'>All bits explained.</span>")
        self.summary.setText("<br>".join(parts))

        self.matches.setRowCount(len(it.matches))
        for i, m in enumerate(it.matches):
            r = m.row
            b = [f"SA {bit_hex(x, 16)}" for x in bits(m.new_sa, 16)]
            b += [f"VN {bit_hex(x, 10)}" for x in bits(m.new_vn, 10)]
            if m.gm_part:
                b.append(f"GM {r.gm}")
            cells = [m.role, r.key, " ".join(r.asw), i18n.desc(r), r.date_label(), ", ".join(b)]
            for c, txt in enumerate(cells):
                tip = _row_tip(r)
                if c == 2 and r.asw:
                    tip = _asw_tip(r.asw) + "\n\n" + tip
                self.matches.setItem(i, c, _item(txt, tip))

    def show_bits(self, table, it) -> None:
        self.type_info.setText(_type_html(it.type_row) if it.type_row else "Type not identified.")
        bmap = bit_map(table, it.zcs, it) if it.type_row else []
        self.bitmap.setRowCount(len(bmap))
        red = QColor(192, 57, 43)
        for i, bi in enumerate(bmap):
            kws = ", ".join(bi.keywords) + (" (?)" if bi.hint else "")
            tip = _asw_tip(bi.keywords)
            if bi.hint:
                tip = ("Not set by a matching row: keyword guessed from other rows "
                       "that use this bit.\n" + tip)
            for r in bi.rows:
                tip += f"\n\n{r.key}: {i18n.desc(r)}\n" + _row_tip(r)
            cells = [bi.key, bi.mask, kws, report.bit_meaning(bi), report.bit_source(bi)]
            for c, txt in enumerate(cells):
                cell = _item(txt, tip.strip())
                if not bi.explained:
                    cell.setForeground(red)
                self.bitmap.setItem(i, c, cell)
        n_un = sum(1 for b in bmap if not b.explained)
        self.lower.setTabText(1, f"Bit map ({len(bmap)} bits, {n_un} unexplained)" if bmap
                              else "Bit map")

    def open_in_determine(self) -> None:
        if self.result is None or self.result.type_row is None:
            QMessageBox.information(self, "Determine", "Interpret a valid ZCS first.")
            return
        self.main.determine_tab.load_from(self.result, self.main.table)
        if self.vin_value:
            self.main.determine_tab.vin.setText(self.vin_value)
        self.main.tabs.setCurrentWidget(self.main.determine_tab)


# ----------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self, data_dir: str | None = None):
        super().__init__()
        self.data_dir = data_dir
        self.table = None
        self.setWindowTitle("pyzeko – BMW coding key (ZCS) determination & interpretation")
        self.resize(1300, 820)

        tb = QToolBar("Main")
        tb.setMovable(False)
        self.addToolBar(tb)
        tb.addWidget(QLabel(" Series "))
        self.series = QComboBox()
        self.series.addItems(list(list_tables(data_dir)))
        tb.addWidget(self.series)
        self.table_info = QLabel("")
        tb.addWidget(self.table_info)
        tb.addSeparator()
        for text, key, fn in [("Copy ZCS", QKeySequence("Ctrl+Shift+C"), self.copy_zcs),
                              ("Save report…", QKeySequence.StandardKey.Save, self.save_report),
                              ("Barcodes → PDF…", QKeySequence("Ctrl+E"), self.save_pdf),
                              ("Print barcodes…", QKeySequence.StandardKey.Print, self.print_barcodes)]:
            a = QAction(text, self)
            a.setShortcut(key)
            a.triggered.connect(fn)
            tb.addAction(a)

        self.settings = QSettings("pyzeko", "pyzeko")
        lang = str(self.settings.value("language", "en"))
        i18n.set_language(lang if lang in i18n.LANGUAGES else "en")
        menu = self.menuBar().addMenu("&Language")
        group = QActionGroup(self)
        self.lang_actions = {}
        for code, name in (("en", "English"), ("de", "Deutsch (original table texts)")):
            a = QAction(name, self, checkable=True)
            a.setChecked(code == i18n.get_language())
            a.triggered.connect(lambda _=False, c=code: self.set_language(c))
            group.addAction(a)
            menu.addAction(a)
            self.lang_actions[code] = a

        self.tabs = QTabWidget()
        self.determine_tab = DetermineTab(self)
        self.interpret_tab = InterpretTab(self)
        self.tabs.addTab(self.determine_tab, "Determine (encode)")
        self.tabs.addTab(self.interpret_tab, "Interpret (decode)")
        self.setCentralWidget(self.tabs)

        self.series.currentTextChanged.connect(self.load_series)
        i = self.series.findText("E39")
        if i >= 0:
            self.series.setCurrentIndex(i)
        self.load_series(self.series.currentText())

    def load_series(self, s: str) -> None:
        if not s:
            return
        try:
            self.table = get_table(s, self.data_dir)
        except Exception as ex:  # noqa: BLE001 – show any load problem to the user
            QMessageBox.critical(self, "Table", str(ex))
            return
        t = self.table
        ok = "checksum ok" if t.checksum_ok else "<span style='color:#c0392b'>checksum BAD</span>"
        self.table_info.setText(f"  {t.name}  index {t.index}  updated {t.updated[:8]}  {ok}  ")
        self.statusBar().showMessage(" | ".join(t.header[:3]))
        self.determine_tab.table_changed()
        self.interpret_tab.table_changed()

    def set_language(self, code: str) -> None:
        i18n.set_language(code)
        self.settings.setValue("language", code)
        self.lang_actions[code].setChecked(True)
        self.determine_tab.refresh_lists()
        self.interpret_tab.recompute()
        self.statusBar().showMessage(
            "Table texts: English (German original in tooltips)" if code == "en"
            else "Table texts: German original", 4000)

    # ---------------------------------------------------------------- actions
    def _current(self):
        tab = self.tabs.currentWidget()
        if tab is self.determine_tab and tab.result is not None:
            return tab.result.zcs, tab.vin_value, tab.report_text
        if tab is self.interpret_tab and tab.result is not None:
            return tab.zcs, tab.vin_value, tab.report_text
        QMessageBox.information(self, "pyzeko", "No coding key on this tab yet.")
        return None

    def copy_zcs(self) -> None:
        cur = self._current()
        if cur:
            a, b, c = cur[0].formatted()
            QGuiApplication.clipboard().setText(f"GM {a}\nSA {b}\nVN {c}\n")
            self.statusBar().showMessage("ZCS copied to clipboard", 3000)

    def save_report(self) -> None:
        cur = self._current()
        if not cur:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save report", "zcs_report.txt", "Text (*.txt)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(cur[2])
            self.statusBar().showMessage(f"saved {path}", 4000)

    def save_pdf(self) -> None:
        cur = self._current()
        if not cur:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Barcodes as PDF", "zcs_barcodes.pdf", "PDF (*.pdf)")
        if path:
            report.save_barcode_pdf(path, f"ZCS {self.table.series}", cur[0], cur[1])
            self.statusBar().showMessage(f"saved {path}", 4000)

    def print_barcodes(self) -> None:
        cur = self._current()
        if not cur:
            return
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        if QPrintDialog(printer, self).exec():
            report.paint_barcodes(printer, f"ZCS {self.table.series}",
                                  report.barcode_items(cur[0], cur[1]))


def run(data_dir: str | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("pyzeko")
    w = MainWindow(data_dir)
    w.show()
    return app.exec()
