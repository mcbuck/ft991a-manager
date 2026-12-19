"""FT-991A Manager main window, styled like the radio's front panel (PySide6)."""
from __future__ import annotations

import csv
import dataclasses
import json
import os
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, QObject, Signal, QTimer, QAbstractTableModel, QModelIndex
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QFrame, QVBoxLayout, QHBoxLayout,
                               QLabel, QPushButton, QComboBox, QStackedWidget, QTableView,
                               QHeaderView, QAbstractItemView, QLineEdit, QCheckBox, QTreeWidget,
                               QTreeWidgetItem, QTextEdit, QProgressBar, QMessageBox, QFileDialog,
                               QInputDialog, QToolButton, QMenu, QButtonGroup)

from .. import __version__
from ..backup import BACKUP_DIR, make_backup, save_backup, load_backup, plan_restore
from ..bands import band_name, band_color
from ..cat import (Radio, BAUD_RATES, PROTECTED_MENUS, LEVELS, DEMO_PORT, available_ports,
                   RadioState, smeter_text)
from ..memory import (MemoryChannel, CHANNELS, TONE_MODES, SHIFTS, channel_label, CSV_FIELDS,
                      to_csv_row, from_csv_row)
from ..menu_defs import MENU
from ..menu_info import SPECS, GROUPS
from . import theme as T
from .dialogs import MemoryDialog, MenuDialog, ReviewDialog
from .widgets import FrequencyDisplay, SegmentMeter, Dial, Knob, BandStrip, Led

SETTINGS = Path(__file__).resolve().parent.parent.parent / "settings.json"

STEPS = [(10, "10 Hz"), (100, "100 Hz"), (500, "500 Hz"), (1000, "1 kHz"), (2500, "2.5 kHz"),
         (5000, "5 kHz"), (6250, "6.25 kHz"), (10000, "10 kHz"), (12500, "12.5 kHz"),
         (25000, "25 kHz"), (100000, "100 kHz")]
TONE_SHORT = {0: "TONE OFF", 1: "CTCSS", 2: "TONE ENC", 3: "DCS", 4: "DCS ENC"}


def load_settings():
    try:
        return json.loads(SETTINGS.read_text())
    except Exception:       # noqa: BLE001
        return {}


def save_settings(d):
    try:
        cur = load_settings()
        cur.update(d)
        SETTINGS.write_text(json.dumps(cur))
    except Exception:       # noqa: BLE001
        pass


def newest_backup():
    try:
        files = sorted(BACKUP_DIR.glob("ft991a-backup-*.json"))
        return files[-1] if files else None
    except Exception:       # noqa: BLE001
        return None


class _Bridge(QObject):
    call = Signal(object)


# --------------------------------------------------------------------------- memory table
class MemoryModel(QAbstractTableModel):
    COLS = ["CH", "TAG", "FREQUENCY", "BAND", "MODE", "SHIFT", "TONE", "CLARIFIER", "STATUS"]

    def __init__(self, app: "MainWindow"):
        super().__init__()
        self.app = app
        self.rows: list[int] = []

    def refresh(self):
        self.beginResetModel()
        a = self.app
        flt = a.mem_filter.text().strip().lower() if hasattr(a, "mem_filter") else ""
        out = []
        for ch in CHANNELS:
            mc = a.mem_view(ch)
            if mc is None and not a.show_empty.isChecked() and ch not in a.pending_mems:
                continue
            if flt:
                hay = f"{channel_label(ch)} {mc.tag if mc else ''} {mc.freq_hz / 1e6 if mc else ''} " \
                      f"{mc.mode_name if mc else ''} {band_name(mc.freq_hz) if mc else ''}".lower()
                if flt not in hay:
                    continue
            out.append(ch)
        self.rows = out
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.COLS)

    def headerData(self, s, o, role=Qt.DisplayRole):
        if o == Qt.Horizontal and role == Qt.DisplayRole:
            return self.COLS[s]
        if o == Qt.Horizontal and role == Qt.TextAlignmentRole and s == 2:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def channel_at(self, row):
        return self.rows[row]

    def row_of(self, ch):
        try:
            return self.rows.index(ch)
        except ValueError:
            return -1

    def data(self, idx, role=Qt.DisplayRole):
        if not idx.isValid():
            return None
        a = self.app
        ch = self.rows[idx.row()]
        c = idx.column()
        mc = a.mem_view(ch)
        pending = ch in a.pending_mems
        on_radio = a.live is not None and not a.live.in_vfo and a.live.channel == ch
        if role == Qt.DisplayRole:
            if c == 0:
                return channel_label(ch)
            if mc is None:
                if c == 8:
                    return "" if ch in a.mems else "not read"
                return ""
            if c == 1:
                return mc.tag
            if c == 2:
                return f"{mc.freq_hz / 1e6:,.4f}".replace(",", " ")
            if c == 3:
                return band_name(mc.freq_hz)
            if c == 4:
                return mc.mode_name
            if c == 5:
                return "" if mc.shift == 0 else SHIFTS[mc.shift]
            if c == 6:
                return "" if mc.tone_mode == 0 else TONE_MODES[mc.tone_mode]
            if c == 7:
                if not (mc.rx_clar or mc.tx_clar or mc.clar_offset):
                    return ""
                return f"{mc.clar_offset:+d} {'RX' if mc.rx_clar else ''}{'TX' if mc.tx_clar else ''}"
            if c == 8:
                if pending:
                    return "EDITED"
                return "ON RADIO" if on_radio else ""
        if role == Qt.ForegroundRole:
            if c == 3 and mc:
                return QColor(band_color(mc.freq_hz))
            if c == 8:
                return QColor(T.AMBER if pending else T.GREEN if on_radio else T.DIM)
            if mc is None:
                return QColor("#4c535c")
            if pending:
                return QColor(T.AMBER)
            return QColor("#c9d1da")
        if role == Qt.BackgroundRole:
            if pending:
                return QColor(T.PENDING_BG)
            if on_radio:
                return QColor("#0f2418")
        if role == Qt.TextAlignmentRole:
            if c == 2:
                return int(Qt.AlignRight | Qt.AlignVCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        if role == Qt.FontRole and c == 8:
            return T.ui(11, 700)
        if role == Qt.ToolTipRole and mc:
            return mc.summary()
        return None


# --------------------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"FT-991A Manager {__version__}")
        self.resize(1320, 900)
        self.setMinimumSize(1100, 760)

        self.radio: Radio | None = None
        self.mems: dict[int, MemoryChannel | None] = {}
        self.pending_mems: dict[int, MemoryChannel] = {}
        self.menus: dict[int, str] = {}
        self.pending_menus: dict[int, str] = {}
        self.session_backup: Path | None = None
        self.busy = False
        self.live: RadioState | None = None
        self.live_raw = 0
        self._undo: list = []
        self._redo: list = []
        self._clip: list[MemoryChannel] = []
        self._poll_gen = 0
        self._tune_target: int | None = None
        self._tune_hold_until = 0.0
        self._quick = ThreadPoolExecutor(max_workers=1)
        self._bridge = _Bridge()
        self._bridge.call.connect(lambda fn: fn())

        s = load_settings()
        self.settings = s
        self.meter_kind = s.get("meter", "S")

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(20, 18, 20, 10)
        outer.setSpacing(14)
        outer.addWidget(self._build_topbar())
        body = QHBoxLayout()
        body.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(12)
        left.addWidget(self._build_lcd())
        self.band_strip = BandStrip()
        self.band_strip.bandClicked.connect(self._on_band)
        left.addWidget(self.band_strip)
        left.addLayout(self._build_fkeys())
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_memory_page())
        self.stack.addWidget(self._build_menu_page())
        self.stack.addWidget(self._build_backup_page())
        self.stack.addWidget(self._build_log_page())
        left.addWidget(self.stack, 1)
        body.addLayout(left, 1)
        body.addWidget(self._build_knob_panel())
        outer.addLayout(body, 1)

        self.prog_lbl = QLabel("")
        self.prog = QProgressBar()
        self.prog.setFixedWidth(240)
        self.prog.setTextVisible(False)
        self.statusBar().addPermanentWidget(self.prog_lbl)
        self.statusBar().addPermanentWidget(self.prog)
        self.prog.hide()

        self._shortcuts()
        self.refresh_mem()
        self.refresh_menu()
        self._update_display()
        self._update_pending()
        self._update_last_backup()
        self.log(f"FT-991A Manager {__version__}. Pick a port and press Connect "
                 f"(choose {DEMO_PORT} to try it with a simulated radio).")

    # ------------------------------------------------------------------ layout
    def _build_topbar(self):
        f = QFrame()
        f.setObjectName("topbar")
        h = QHBoxLayout(f)
        h.setContentsMargins(16, 8, 12, 8)
        h.setSpacing(10)
        brand = QLabel("FT-991A <span style='color:#8a929c;font-weight:500'>MANAGER</span>")
        brand.setObjectName("brand")
        h.addWidget(brand)
        h.addSpacing(14)
        h.addWidget(QLabel("Port"))
        self.port_cb = QComboBox()
        self.port_cb.setEditable(True)
        ports = [p for p, _ in available_ports()]
        want = self.settings.get("port", "COM4")
        for p in dict.fromkeys(ports + [want, DEMO_PORT]):
            self.port_cb.addItem(p)
        self.port_cb.setCurrentText(want)
        self.port_cb.setMinimumWidth(100)
        h.addWidget(self.port_cb)
        h.addWidget(QLabel("Baud"))
        self.baud_cb = QComboBox()
        self.baud_cb.addItems([str(b) for b in BAUD_RATES])
        self.baud_cb.setCurrentText(str(self.settings.get("baud", 4800)))
        h.addWidget(self.baud_cb)
        self.conn_btn = QPushButton("Connect")
        self.conn_btn.clicked.connect(self.toggle_connect)
        h.addWidget(self.conn_btn)
        h.addSpacing(8)
        self.led = Led()
        h.addWidget(self.led)
        self.status_lbl = QLabel("Not connected")
        self.status_lbl.setObjectName("dim")
        h.addWidget(self.status_lbl)
        h.addStretch(1)
        self.last_backup_lbl = QLabel("")
        self.last_backup_lbl.setObjectName("dim")
        h.addWidget(self.last_backup_lbl)
        self.writes_btn = QPushButton("WRITES LOCKED")
        self.writes_btn.setObjectName("writes")
        self.writes_btn.setCheckable(True)
        self.writes_btn.setToolTip("Writing to the radio (memories, menus, tuning) is off until you unlock it")
        self.writes_btn.toggled.connect(self._on_writes)
        h.addWidget(self.writes_btn)
        return f

    def _chip(self, fg, bg):
        lab = QLabel("")
        lab.setObjectName("chip")
        lab.setStyleSheet(f"color:{fg}; background:{bg};")
        return lab

    def _build_lcd(self):
        f = QFrame()
        f.setObjectName("lcd")
        v = QVBoxLayout(f)
        v.setContentsMargins(22, 14, 22, 12)
        v.setSpacing(6)
        chips = QHBoxLayout()
        chips.setSpacing(8)
        self.chip_where = self._chip(T.CYAN, "#0f3550")
        self.chip_mode = self._chip("#ffc24a", "#3a2a05")
        self.chip_mem = self._chip(T.GREEN, "#13261b")
        self.chip_tone = self._chip("#b7bec7", "#1a1d22")
        self.chip_band = QLabel("")
        self.chip_band.setFont(T.mono(15))
        for c in (self.chip_where, self.chip_mode, self.chip_mem, self.chip_tone):
            chips.addWidget(c)
        chips.addStretch(1)
        chips.addWidget(self.chip_band)
        v.addLayout(chips)
        self.freq = FrequencyDisplay()
        self.freq.tuneRequested.connect(self._tune_to)
        self.freq.editRequested.connect(self._type_freq)
        v.addWidget(self.freq)
        self.tag_lbl = QLabel("")
        self.tag_lbl.setFont(T.mono(20))
        self.tag_lbl.setStyleSheet(f"color:{T.CYAN}; letter-spacing:2px;")
        v.addWidget(self.tag_lbl)
        self.meter = SegmentMeter()
        v.addWidget(self.meter)
        mrow = QHBoxLayout()
        mrow.setSpacing(6)
        self.meter_read = QLabel("")
        self.meter_read.setObjectName("dim")
        mrow.addWidget(self.meter_read)
        mrow.addStretch(1)
        self.meter_group = QButtonGroup(self)
        for k in ("S", "PO", "SWR", "ALC", "COMP"):
            b = QPushButton(k)
            b.setObjectName("small")
            b.setCheckable(True)
            b.setChecked(k == self.meter_kind)
            b.setToolTip("S is read on receive. PO, SWR, ALC and COMP read while transmitting.")
            self.meter_group.addButton(b)
            b.clicked.connect(lambda _=False, k=k: self._set_meter(k))
            mrow.addWidget(b)
        v.addLayout(mrow)
        return f

    def _build_fkeys(self):
        h = QHBoxLayout()
        h.setSpacing(10)
        self.fkeys = QButtonGroup(self)
        for i, name in enumerate(["MEMORY", "MENU", "BACKUP", "LOG"]):
            b = QPushButton(name)
            b.setObjectName("fkey")
            b.setCheckable(True)
            b.setChecked(i == 0)
            self.fkeys.addButton(b, i)
            h.addWidget(b)
        self.fkeys.idClicked.connect(lambda i: self.stack.setCurrentIndex(i))
        return h

    def _small(self, text, slot, tip=None):
        b = QPushButton(text)
        b.setObjectName("small")
        b.clicked.connect(slot)
        if tip:
            b.setToolTip(tip)
        return b

    def _build_memory_page(self):
        page = QFrame()
        page.setObjectName("tape")
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(self._small("Read all", self.read_memories, "Read every channel from the radio"))
        bar.addWidget(self._small("Edit", self.edit_memory, "Edit the selected channel (F2 or double-click)"))
        bar.addWidget(self._small("Tune radio", self.tune_to_channel,
                                  "Switch the radio to the selected channel (Enter). Needs writes unlocked."))
        self.undo_btn = self._small("Undo", self.undo, "Ctrl+Z")
        self.redo_btn = self._small("Redo", self.redo, "Ctrl+Y")
        bar.addWidget(self.undo_btn)
        bar.addWidget(self.redo_btn)
        bar.addWidget(self._small("Discard", self.discard_mem_edits, "Discard all channel edits"))
        bar.addWidget(self._small("Write edits", self.write_memories, "Write edited channels to the radio"))
        bar.addStretch(1)
        self.mem_filter = QLineEdit()
        self.mem_filter.setPlaceholderText("Filter")
        self.mem_filter.setToolTip("Filter by tag, frequency, mode or band. Right-click a channel for copy/paste.")
        self.mem_filter.setMinimumWidth(110)
        self.mem_filter.setMaximumWidth(180)
        self.mem_filter.textChanged.connect(self.refresh_mem)
        bar.addWidget(self.mem_filter)
        self.show_empty = QCheckBox("Show empty")
        self.show_empty.setChecked(True)
        self.show_empty.toggled.connect(self.refresh_mem)
        bar.addWidget(self.show_empty)
        more = QToolButton()
        more.setText("More ▾")
        more.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(more)
        m.addAction("Copy channel(s)\tCtrl+C", self.copy_channels)
        m.addAction("Paste onto selected\tCtrl+V", self.paste_channels)
        m.addSeparator()
        m.addAction("Import CSV…", self.import_csv)
        m.addAction("Export CSV…", self.export_csv)
        more.setMenu(m)
        more.setStyleSheet("QToolButton{background:#2a2e34;border:1px solid #000;border-radius:6px;"
                           "padding:4px 10px;min-height:20px;} QToolButton::menu-indicator{image:none;}")
        bar.addWidget(more)
        v.addLayout(bar)
        self.mem_model = MemoryModel(self)
        tv = QTableView()
        tv.setModel(self.mem_model)
        tv.setSelectionBehavior(QAbstractItemView.SelectRows)
        tv.setSelectionMode(QAbstractItemView.ExtendedSelection)
        tv.verticalHeader().hide()
        tv.verticalHeader().setDefaultSectionSize(34)
        tv.setShowGrid(False)
        tv.setWordWrap(False)
        hh = tv.horizontalHeader()
        for i, w in enumerate((70, 160, 140, 70, 100, 80, 130, 120, 90)):
            tv.setColumnWidth(i, w)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        tv.doubleClicked.connect(lambda _i: self.edit_memory())
        tv.setContextMenuPolicy(Qt.CustomContextMenu)
        tv.customContextMenuRequested.connect(self._mem_context)
        tv.selectionModel().selectionChanged.connect(lambda *_: self._on_mem_select())
        self.mem_tv = tv
        v.addWidget(tv, 1)
        return page

    def _build_menu_page(self):
        page = QFrame()
        page.setObjectName("tape")
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(self._small("Read all", self.read_menus))
        bar.addWidget(self._small("Edit", self.edit_menu, "Double-click a row"))
        bar.addWidget(self._small("Undo", self.undo, "Ctrl+Z"))
        bar.addWidget(self._small("Discard edits", self.discard_menu_edits))
        bar.addWidget(self._small("Write edits", self.write_menus))
        bar.addStretch(1)
        self.menu_filter = QLineEdit()
        self.menu_filter.setPlaceholderText("Filter (name or number)")
        self.menu_filter.setMaximumWidth(220)
        self.menu_filter.textChanged.connect(self.refresh_menu)
        bar.addWidget(self.menu_filter)
        v.addLayout(bar)
        tw = QTreeWidget()
        tw.setColumnCount(5)
        tw.setHeaderLabels(["NO", "NAME", "SETTING", "RAW", "STATUS"])
        tw.setRootIsDecorated(True)
        tw.setUniformRowHeights(True)
        tw.setColumnWidth(0, 110)
        tw.setColumnWidth(1, 260)
        tw.setColumnWidth(2, 220)
        tw.setColumnWidth(3, 90)
        tw.itemDoubleClicked.connect(lambda *_: self.edit_menu())
        self.menu_tw = tw
        v.addWidget(tw, 1)
        return page

    def _build_backup_page(self):
        page = QFrame()
        page.setObjectName("tape")
        v = QVBoxLayout(page)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(12)
        t = QLabel("A backup reads every memory channel and every menu item from the radio and saves "
                   "them to a JSON file. Reading never changes the radio.")
        t.setWordWrap(True)
        v.addWidget(t)
        row = QHBoxLayout()
        for text, slot in (("Back up radio now", self.backup_now), ("Restore from backup…", self.restore),
                           ("Open backups folder", self.open_backups),
                           ("Load backup into view (no radio)", self.view_backup)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        t2 = QLabel("Restore compares the backup with the radio and shows a side-by-side list of what "
                    "differs. Only those items are written, after you confirm. Menus 031-033 (CAT link) "
                    "and 087 are never written.")
        t2.setObjectName("dim")
        t2.setWordWrap(True)
        v.addWidget(t2)
        v.addStretch(1)
        return page

    def _build_log_page(self):
        self.log_txt = QTextEdit()
        self.log_txt.setObjectName("log")
        self.log_txt.setReadOnly(True)
        return self.log_txt

    def _build_knob_panel(self):
        f = QFrame()
        f.setObjectName("knobpanel")
        f.setFixedWidth(300)
        v = QVBoxLayout(f)
        v.setContentsMargins(12, 16, 12, 16)
        v.setSpacing(10)
        kr = QHBoxLayout()
        kr.setSpacing(4)
        self.knobs = {}
        for name, label in (("AF", "AF GAIN"), ("RF", "RF GAIN"), ("SQL", "SQL")):
            k = Knob(label, LEVELS[name][1])
            k.valueCommitted.connect(lambda val, name=name: self._set_level(name, val))
            self.knobs[name] = k
            kr.addWidget(k)
        v.addLayout(kr)
        lab = QLabel("MAIN DIAL · scroll or drag")
        lab.setObjectName("section")
        lab.setAlignment(Qt.AlignCenter)
        v.addWidget(lab)
        self.dial = Dial()
        self.dial.stepped.connect(self._on_dial)
        v.addWidget(self.dial, 0, Qt.AlignHCenter)
        sr = QHBoxLayout()
        sl = QLabel("STEP")
        sl.setObjectName("section")
        sr.addWidget(sl)
        self.step_cb = QComboBox()
        for hz, text in STEPS:
            self.step_cb.addItem(text, hz)
        i = self.step_cb.findData(self.settings.get("step", 1000))
        self.step_cb.setCurrentIndex(i if i >= 0 else 3)
        self.step_cb.currentIndexChanged.connect(lambda _i: save_settings({"step": self.step_cb.currentData()}))
        sr.addWidget(self.step_cb, 1)
        self.vm_btn = QPushButton("V/M")
        self.vm_btn.setToolTip("Same as the radio's V/M key: switch between VFO and memory. Needs writes unlocked.")
        self.vm_btn.clicked.connect(self._press_vm)
        sr.addWidget(self.vm_btn)
        v.addLayout(sr)
        v.addStretch(1)
        self.store_btn = QPushButton("STORE VFO TO CH —")
        self.store_btn.setToolTip("Copy the radio's current frequency and mode into the selected channel "
                                  "as an edit (nothing is written until you press Write).")
        self.store_btn.clicked.connect(self.store_vfo)
        v.addWidget(self.store_btn)
        self.pending_btn = QPushButton("NO EDITS PENDING")
        self.pending_btn.setObjectName("pending")
        self.pending_btn.clicked.connect(self.write_all_pending)
        v.addWidget(self.pending_btn)
        return f

    def _shortcuts(self):
        QShortcut(QKeySequence.Undo, self, self.undo)
        QShortcut(QKeySequence.Redo, self, self.redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, self.redo)
        for seq, fn in ((QKeySequence.Copy, self.copy_channels), (QKeySequence.Paste, self.paste_channels),
                        (QKeySequence("F2"), self.edit_memory), (QKeySequence("Return"), self.tune_to_channel),
                        (QKeySequence("Enter"), self.tune_to_channel),
                        (QKeySequence.Delete, self.discard_selected_edits)):
            sc = QShortcut(seq, self.mem_tv, fn)
            sc.setContext(Qt.WidgetShortcut)
        for i in range(4):
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self,
                      lambda i=i: (self.fkeys.button(i).setChecked(True), self.stack.setCurrentIndex(i)))

    # ------------------------------------------------------------------ helpers
    def ui(self, fn):
        """Run fn on the GUI thread."""
        self._bridge.call.emit(fn)

    def log(self, msg, level="info"):
        color = {"info": T.TEXT, "ok": T.GREEN, "warn": "#ffc24a", "err": T.RED}[level]
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_txt.append(f"<span style='color:{T.DIM}'>{ts}</span> "
                            f"<span style='color:{color}'>{escape(msg)}</span>")
        self.log_txt.moveCursor(QTextCursor.End)
        if level in ("err", "warn"):
            self.statusBar().showMessage(msg, 8000)

    def flash(self, msg):
        self.statusBar().showMessage(msg, 6000)

    def run_bg(self, label, work, done=None):
        if self.busy:
            QMessageBox.information(self, "Busy", "Another radio operation is still running.")
            return
        self.busy = True
        self.prog_lbl.setText(label)
        self.prog.setValue(0)
        self.prog.show()

        def progress(i, n):
            self.ui(lambda: (self.prog.setMaximum(n), self.prog.setValue(i)))

        def runner():
            try:
                res, err = work(progress), None
            except Exception as e:      # noqa: BLE001
                res, err = None, e
                traceback.print_exc()

            def finish():
                self.busy = False
                self.prog_lbl.setText("")
                self.prog.hide()
                if err:
                    self.log(f"ERROR during {label}: {err}", "err")
                    QMessageBox.critical(self, label, str(err))
                elif done:
                    done(res)
            self.ui(finish)
        threading.Thread(target=runner, daemon=True).start()

    def quick(self, label, fn):
        """Run a short radio command off the GUI thread; log failures."""
        def job():
            try:
                fn()
            except Exception as e:      # noqa: BLE001
                self.ui(lambda e=e: self.log(f"{label}: {e}", "err"))
        self._quick.submit(job)

    @property
    def connected(self):
        return bool(self.radio and self.radio.is_open)

    def need_radio(self):
        if not self.connected:
            QMessageBox.warning(self, "Not connected", "Connect to the radio first.")
            return False
        return True

    def need_writes(self):
        if not self.need_radio():
            return False
        if not self.writes_btn.isChecked():
            QMessageBox.warning(self, "Writes are locked",
                                "Unlock writes (top right) before writing to the radio.")
            return False
        return True

    def can_control(self, what="Tuning from the app"):
        """Live control (tuning, knobs, recall): needs a link and writes unlocked; no popups."""
        if not self.connected:
            self.flash(f"{what} needs a connected radio.")
            return False
        if not self.writes_btn.isChecked():
            self.flash(f"{what} changes the radio: unlock writes first (top right).")
            return False
        return True

    # ------------------------------------------------------------------ connection
    def toggle_connect(self):
        if self.connected:
            self._poll_gen += 1
            self.radio.close()
            self.radio = None
            self.live = None
            self.writes_btn.setChecked(False)
            self.status_lbl.setText("Not connected")
            self.led.set_color(None)
            self.conn_btn.setText("Connect")
            self.log("Disconnected.")
            self._update_display()
            self.refresh_mem()
            return
        port, baud = self.port_cb.currentText().strip(), int(self.baud_cb.currentText())

        def done(r):
            self.radio = r
            r.allow_writes = False
            self.writes_btn.setChecked(False)
            demo = port.upper() == DEMO_PORT
            self.status_lbl.setText(f"CAT LINK · {port}" + ("" if demo else f" · {baud} baud")
                                    + (" (simulated radio)" if demo else ""))
            self.led.set_color("#3ddc84")
            self.conn_btn.setText("Disconnect")
            self.log(f"Connected to FT-991A on {port}" + ("" if demo else f" at {baud} baud") + ".", "ok")
            save_settings({"port": port, "baud": baud})
            self._start_poll(r, baud)
        self.run_bg("Connecting", lambda p: Radio(port, baud).open(), done)

    def _start_poll(self, radio, baud):
        self._poll_gen += 1
        gen = self._poll_gen
        interval = 0.4 if baud <= 4800 and radio.port.upper() != DEMO_PORT else 0.2

        def loop():
            fails, i = 0, 0
            while self._poll_gen == gen and radio.is_open:
                if not self.busy:
                    try:
                        st = radio.read_state()
                        kind = self.meter_kind
                        if kind == "S":
                            raw = radio.read_smeter()
                        else:
                            raw = radio.read_meter(kind) if radio.is_transmitting() else 0
                        levels = None
                        if i % 10 == 0:
                            levels = {k: radio.read_level(k) for k in LEVELS}
                        fails = 0
                        if self._poll_gen == gen:
                            self.ui(lambda st=st, raw=raw, levels=levels: self._on_live(st, raw, levels))
                    except Exception as e:      # noqa: BLE001
                        fails += 1
                        if fails == 3:
                            self.ui(lambda e=e: (self.log(f"Live display lost contact with the radio: {e}", "warn"),
                                                 self.led.set_color("#ffb43a")))
                    i += 1
                time.sleep(interval)
        threading.Thread(target=loop, daemon=True).start()

    def _on_writes(self, on):
        if on:
            if not self.connected:
                self.writes_btn.setChecked(False)
                self.flash("Connect to the radio before unlocking writes.")
                return
            ok = QMessageBox.question(
                self, "Unlock writes",
                "Allow this app to change the radio?\n\nThat covers memories, menu settings, and live "
                "control (tuning, knobs, channel recall).\n\nBefore the first memory or menu write, the app "
                "takes a full backup automatically. Every memory and menu write is read back to verify it.")
            if ok != QMessageBox.Yes:
                self.writes_btn.blockSignals(True)
                self.writes_btn.setChecked(False)
                self.writes_btn.blockSignals(False)
                on = False
        self.writes_btn.setText("WRITES ALLOWED" if on else "WRITES LOCKED")
        if self.radio:
            self.radio.allow_writes = on

    def closeEvent(self, e):
        if self.pending_mems or self.pending_menus:
            if QMessageBox.question(self, "Unsaved edits",
                                    "You have edits not written to the radio. Quit anyway?") != QMessageBox.Yes:
                e.ignore()
                return
        self._poll_gen += 1
        if self.radio:
            self.radio.close()
        self._quick.shutdown(wait=False)
        e.accept()

    # ------------------------------------------------------------------ live display
    def _on_live(self, st: RadioState, raw: int, levels):
        prev_ch = (self.live.channel, self.live.vfo_mem) if self.live else None
        self.live = st
        self.live_raw = raw
        if levels:
            for k, val in levels.items():
                self.knobs[k].set_value(val)
        self._update_display()
        if prev_ch != (st.channel, st.vfo_mem):
            self.mem_tv.viewport().update()

    def _update_display(self):
        st = self.live
        if st is not None:
            hz = st.freq_hz
            if time.monotonic() < self._tune_hold_until and self._tune_target is not None:
                hz = self._tune_target
            self.freq.set_hz(hz)
            self.chip_where.setText("VFO-A" if st.in_vfo else st.where)
            self.chip_mode.setText(st.mode_name)
            self.chip_mem.setText(f"MEM {channel_label(st.channel)}" if st.channel in CHANNELS else "MEM —")
            self.chip_mem.setVisible(not st.in_vfo)
            self.chip_tone.setText(TONE_SHORT.get(st.tone_mode, ""))
            tag = ""
            if not st.in_vfo:
                mc = self.mems.get(st.channel)
                tag = mc.tag if mc else ""
            self.tag_lbl.setText(tag or " ")
            self.chip_band.setText(band_name(hz))
            self.chip_band.setStyleSheet(f"color:{band_color(hz)}")
            self.band_strip.set_hz(hz)
            self.meter.set_value(self.live_raw, self.meter_kind)
            self.meter_read.setText(smeter_text(self.live_raw) if self.meter_kind == "S" else
                                    f"{self.meter_kind} {self.live_raw}/255 (reads while transmitting)")
            self.vm_btn.setEnabled(True)
            return
        # not connected: preview the selected channel
        ch = self._selected_channel()
        mc = self.mem_view(ch) if ch else None
        self.chip_where.setText("PREVIEW" if mc else "NO RADIO")
        self.chip_mem.setVisible(bool(mc))
        self.chip_mem.setText(f"MEM {channel_label(ch)}" if mc else "")
        self.chip_mode.setText(mc.mode_name if mc else "—")
        self.chip_tone.setText(TONE_SHORT.get(mc.tone_mode, "") if mc else "")
        self.tag_lbl.setText((mc.tag if mc else "") or " ")
        hz = mc.freq_hz if mc else None
        self.freq.set_hz(hz, dimmed=True)
        self.chip_band.setText(band_name(hz) if hz else "")
        self.chip_band.setStyleSheet(f"color:{band_color(hz)}")
        self.band_strip.set_hz(hz)
        self.meter.set_value(0, self.meter_kind)
        self.meter_read.setText("Connect to see the live meter")

    def _set_meter(self, k):
        self.meter_kind = k
        save_settings({"meter": k})
        self._update_display()

    # ------------------------------------------------------------------ live control
    def _current_hz(self):
        if self._tune_target is not None and time.monotonic() < self._tune_hold_until:
            return self._tune_target
        return self.live.freq_hz if self.live else None

    def _tune_to(self, hz: int):
        if not self.can_control():
            return
        if self.live and not self.live.in_vfo:
            self.flash("The radio is on a memory channel. Press V/M to go to VFO, then tune.")
            return
        hz = max(30_000, min(470_000_000, int(hz)))
        self._tune_target = hz
        self._tune_hold_until = time.monotonic() + 0.8
        self._update_display()
        if not hasattr(self, "_tune_timer"):
            self._tune_timer = QTimer(self)
            self._tune_timer.setSingleShot(True)
            self._tune_timer.setInterval(90)
            self._tune_timer.timeout.connect(self._send_tune)
        if not self._tune_timer.isActive():
            self._tune_timer.start()

    def _send_tune(self):
        hz = self._tune_target
        radio = self.radio
        if hz is None or radio is None:
            return
        self._tune_hold_until = time.monotonic() + 0.8
        self.quick("Tuning", lambda: radio.set_vfo_a(hz))

    def _on_dial(self, steps):
        hz = self._current_hz()
        if hz is None:
            self.can_control()
            return
        step = self.step_cb.currentData()
        # snap onto the step grid in the direction of travel, then move
        base = (hz // step) * step if steps > 0 else -((-hz) // step) * step
        self._tune_to(base + steps * step)

    def _type_freq(self):
        if not self.can_control("Typing a frequency"):
            return
        cur = (self._current_hz() or 14_074_000) / 1e6
        val, ok = QInputDialog.getDouble(self, "Tune VFO-A", "Frequency (MHz):", cur, 0.03, 470.0, 6)
        if ok:
            self._tune_to(round(val * 1e6))

    def _on_band(self, band):
        self._tune_to(band.jump_hz)

    def _press_vm(self):
        if not self.can_control("V/M"):
            return
        radio = self.radio
        self.quick("V/M", lambda: radio.command("VM;", expect_answer=False))

    def _set_level(self, name, value):
        if not self.can_control(f"The {name} knob"):
            return
        radio = self.radio
        self.quick(f"{name} level", lambda: radio.set_level(name, value))

    # ------------------------------------------------------------------ undo / pending
    def _snapshot(self):
        return ({k: dataclasses.replace(v) for k, v in self.pending_mems.items()}, dict(self.pending_menus))

    def checkpoint(self):
        self._undo.append(self._snapshot())
        del self._undo[:-100]
        self._redo.clear()

    def _restore(self, snap):
        self.pending_mems, self.pending_menus = snap
        self.refresh_mem()
        self.refresh_menu()

    def undo(self):
        if not self._undo:
            self.flash("Nothing to undo.")
            return
        self._redo.append(self._snapshot())
        self._restore(self._undo.pop())
        self.flash("Undone.")

    def redo(self):
        if not self._redo:
            self.flash("Nothing to redo.")
            return
        self._undo.append(self._snapshot())
        self._restore(self._redo.pop())
        self.flash("Redone.")

    def _update_pending(self):
        n = len(self.pending_mems) + len(self.pending_menus)
        self.pending_btn.setText(f"{n} EDIT{'S' if n != 1 else ''} PENDING · REVIEW" if n else "NO EDITS PENDING")
        self.pending_btn.setEnabled(bool(n))
        self.undo_btn.setEnabled(bool(self._undo))
        self.redo_btn.setEnabled(bool(self._redo))

    def _update_last_backup(self):
        p = newest_backup()
        if p:
            try:
                ts = datetime.strptime(p.stem.replace("ft991a-backup-", ""), "%Y%m%d-%H%M%S")
                self.last_backup_lbl.setText(f"Last backup {ts.strftime('%d %b, %H:%M')}")
            except ValueError:
                self.last_backup_lbl.setText(f"Last backup {p.name}")
        else:
            self.last_backup_lbl.setText("No backup yet")

    def ensure_session_backup(self, progress):
        if self.session_backup:
            return
        mems = self.radio.read_all_memories(progress)
        menus = self.radio.read_all_menus(progress)
        path = save_backup(make_backup(mems, menus, note="automatic backup before first write"))
        self.session_backup = path
        self.ui(lambda: (self.log(f"Automatic backup saved: {path}", "ok"), self._update_last_backup()))

    # ------------------------------------------------------------------ memories
    def mem_view(self, ch):
        return self.pending_mems.get(ch, self.mems.get(ch))

    def refresh_mem(self):
        sel = self._selected_channels()
        self.mem_model.refresh()
        sm = self.mem_tv.selectionModel()
        for ch in sel:
            r = self.mem_model.row_of(ch)
            if r >= 0:
                sm.select(self.mem_model.index(r, 0),
                          sm.SelectionFlag.Select | sm.SelectionFlag.Rows)
        self._update_pending()
        self._on_mem_select()

    def _selected_channels(self):
        if not hasattr(self, "mem_tv"):
            return []
        rows = sorted({i.row() for i in self.mem_tv.selectionModel().selectedRows()})
        return [self.mem_model.channel_at(r) for r in rows if r < len(self.mem_model.rows)]

    def _selected_channel(self):
        s = self._selected_channels()
        return s[0] if s else None

    def _on_mem_select(self):
        ch = self._selected_channel()
        self.store_btn.setText(f"STORE VFO TO CH {channel_label(ch)}" if ch else "STORE VFO TO CH —")
        if self.live is None:
            self._update_display()

    def _mem_context(self, pos):
        m = QMenu(self)
        m.addAction("Edit…", self.edit_memory)
        m.addAction("Tune radio to this channel", self.tune_to_channel)
        m.addAction("Store radio's VFO here", self.store_vfo)
        m.addSeparator()
        m.addAction("Copy", self.copy_channels)
        m.addAction("Paste", self.paste_channels)
        m.addAction("Discard edit", self.discard_selected_edits)
        m.exec(self.mem_tv.viewport().mapToGlobal(pos))

    def read_memories(self):
        if not self.need_radio():
            return

        def done(res):
            self.mems = res
            self.refresh_mem()
            self.log(f"Read {len(res)} channels, {sum(1 for m in res.values() if m)} in use.", "ok")
        self.run_bg("Reading memories", lambda p: self.radio.read_all_memories(p), done)

    def edit_memory(self):
        ch = self._selected_channel()
        if ch is None:
            return
        d = MemoryDialog(self, ch, self.mem_view(ch))
        if d.exec() and d.result_mc:
            self.checkpoint()
            self._set_mem_edit(d.result_mc)
            self.refresh_mem()

    def _set_mem_edit(self, mc: MemoryChannel):
        orig = self.mems.get(mc.channel)
        if orig is not None and orig.same_settings(mc):
            self.pending_mems.pop(mc.channel, None)
        else:
            self.pending_mems[mc.channel] = mc

    def tune_to_channel(self):
        ch = self._selected_channel()
        if ch is None or not self.can_control("Tuning to a channel"):
            return
        if ch not in self.mems or self.mems.get(ch) is None:
            self.flash("That channel is empty on the radio (or not read yet).")
            return
        radio = self.radio
        self.quick("Recall channel", lambda: radio.recall_memory(ch))
        self.log(f"Radio switched to memory {channel_label(ch)}.")

    def store_vfo(self):
        ch = self._selected_channel()
        if ch is None:
            self.flash("Select a channel first.")
            return
        if self.live is None:
            self.flash("Connect to the radio to store its current frequency.")
            return
        cur = self.mem_view(ch)
        mc = MemoryChannel(channel=ch, freq_hz=self.live.freq_hz, mode=self.live.mode,
                           tag=cur.tag if cur else "", tone_mode=self.live.tone_mode, shift=self.live.shift)
        try:
            mc.validate()
        except ValueError as e:
            self.flash(str(e))
            return
        self.checkpoint()
        self._set_mem_edit(mc)
        self.refresh_mem()
        self.log(f"Channel {mc.label}: set to {mc.freq_hz / 1e6:.6f} MHz {mc.mode_name} (edit, not written yet).")

    def copy_channels(self):
        chans = [self.mem_view(ch) for ch in self._selected_channels()]
        self._clip = [dataclasses.replace(m) for m in chans if m]
        self.flash(f"Copied {len(self._clip)} channel(s)." if self._clip else "Nothing to copy (empty channels).")

    def paste_channels(self):
        start = self._selected_channel()
        if not self._clip or start is None:
            self.flash("Copy a channel, select where it goes, then paste.")
            return
        i = CHANNELS.index(start)
        targets = CHANNELS[i:i + len(self._clip)]
        self.checkpoint()
        for src, ch in zip(self._clip, targets):
            self._set_mem_edit(dataclasses.replace(src, channel=ch))
        self.refresh_mem()
        self.flash(f"Pasted {len(targets)} channel(s) as edits starting at {channel_label(start)}.")

    def discard_selected_edits(self):
        sel = [ch for ch in self._selected_channels() if ch in self.pending_mems]
        if not sel:
            return
        self.checkpoint()
        for ch in sel:
            self.pending_mems.pop(ch, None)
        self.refresh_mem()

    def discard_mem_edits(self):
        if not self.pending_mems:
            return
        self.checkpoint()
        self.pending_mems.clear()
        self.refresh_mem()

    def _mem_rows(self, items):
        return [(f"Channel {mc.label}", self.mems[mc.channel].summary() if self.mems.get(mc.channel) else "(empty)",
                 mc.summary()) for mc in items]

    def _menu_rows(self, items):
        rows = []
        for n, v in items:
            sp = SPECS[n]
            old = self.menus.get(n)
            rows.append((f"Menu {n:03d} {MENU[n][0]}", f"{sp.label_for(old)}  ({old})", f"{sp.label_for(v)}  ({v})"))
        return rows

    def write_memories(self):
        if not self.pending_mems:
            QMessageBox.information(self, "Nothing to write", "No edited channels.")
            return
        if not self.need_writes():
            return
        items = [self.pending_mems[k] for k in sorted(self.pending_mems)]
        if not ReviewDialog.ask(self, "Write memory channels",
                                f"Write {len(items)} channel(s) to the radio?", self._mem_rows(items)):
            return
        self._write(items, [])

    def _write(self, mems, menus, label="Writing to radio"):
        def work(progress):
            self.ensure_session_backup(progress)
            out = []
            total = len(mems) + len(menus)
            for i, mc in enumerate(mems):
                try:
                    out.append(("m", mc.channel, self.radio.write_memory(mc), None))
                except Exception as e:      # noqa: BLE001
                    out.append(("m", mc.channel, None, e))
                progress(i + 1, total)
            for j, (n, v) in enumerate(menus):
                try:
                    out.append(("n", n, self.radio.write_menu(n, v, self.menus.get(n)), None))
                except Exception as e:      # noqa: BLE001
                    out.append(("n", n, None, e))
                progress(len(mems) + j + 1, total)
            return out

        def done(out):
            fails = 0
            for kind, key, back, err in out:
                what = f"Channel {channel_label(key)}" if kind == "m" else f"Menu {key:03d} {MENU[key][0]}"
                if err:
                    fails += 1
                    self.log(f"{what}: FAILED: {err}", "err")
                    continue
                if kind == "m":
                    self.mems[key] = back
                    self.pending_mems.pop(key, None)
                    self.log(f"{what}: written and verified ({back.summary()}).", "ok")
                else:
                    self.menus[key] = back
                    self.pending_menus.pop(key, None)
                    self.log(f"{what}: set to {SPECS[key].label_for(back)} ({back}) and verified.", "ok")
            self._undo.clear()
            self._redo.clear()
            self.refresh_mem()
            self.refresh_menu()
            if fails:
                QMessageBox.critical(self, "Some writes failed", f"{fails} item(s) failed. See the LOG page.")
        self.run_bg(label, work, done)

    def write_all_pending(self):
        if not (self.pending_mems or self.pending_menus):
            return
        if not self.need_writes():
            return
        mems = [self.pending_mems[k] for k in sorted(self.pending_mems)]
        menus = sorted(self.pending_menus.items())
        rows = self._mem_rows(mems) + self._menu_rows(menus)
        if not ReviewDialog.ask(self, "Review edits", f"Write {len(mems)} channel(s) and {len(menus)} menu "
                                f"item(s) to the radio?", rows):
            return
        self._write(mems, menus)

    def export_csv(self):
        rows = [self.mem_view(ch) for ch in CHANNELS if self.mem_view(ch)]
        if not rows:
            QMessageBox.information(self, "Nothing to export", "Read the memories from the radio first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", "ft991a-memories.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            w.writeheader()
            for mc in rows:
                w.writerow(to_csv_row(mc))
        self.log(f"Exported {len(rows)} channels to {path}", "ok")

    def import_csv(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import CSV", "", "CSV (*.csv)")
        if not path:
            return
        n, errors = 0, []
        self.checkpoint()
        with open(path, newline="", encoding="utf-8-sig") as f:
            for i, row in enumerate(csv.DictReader(f), start=2):
                try:
                    mc = from_csv_row(row)
                    mc.validate()
                    self._set_mem_edit(mc)
                    n += 1
                except Exception as e:      # noqa: BLE001
                    errors.append(f"line {i}: {e}")
        self.refresh_mem()
        self.log(f"Imported {n} channels from {path} as edits (not yet written to the radio).", "ok")
        for e in errors:
            self.log("  " + e, "warn")
        if errors:
            QMessageBox.warning(self, "Import", f"{len(errors)} row(s) skipped. See the LOG page.")

    # ------------------------------------------------------------------ menus
    def refresh_menu(self):
        tw = self.menu_tw
        open_groups = {tw.topLevelItem(i).text(0) for i in range(tw.topLevelItemCount())
                       if tw.topLevelItem(i).isExpanded()}
        first = tw.topLevelItemCount() == 0
        sel = [it.data(0, Qt.UserRole) for it in tw.selectedItems()]
        tw.clear()
        flt = self.menu_filter.text().strip().lower()
        for gname, ns in GROUPS:
            gi = None
            for n in sorted(ns):
                if n not in MENU:
                    continue
                name = MENU[n][0]
                if flt and flt not in name.lower() and flt not in f"{n:03d}" and flt not in gname.lower():
                    continue
                if gi is None:
                    gi = QTreeWidgetItem([gname.upper()])
                    gi.setForeground(0, QColor(T.CYAN))
                    gi.setFont(0, T.ui(12, 700))
                    gi.setFlags(Qt.ItemIsEnabled)
                    tw.addTopLevelItem(gi)
                    gi.setFirstColumnSpanned(True)
                sp = SPECS[n]
                raw = self.pending_menus.get(n, self.menus.get(n, ""))
                status = ""
                it = QTreeWidgetItem([f"{n:03d}", name, sp.label_for(raw), raw, status])
                it.setData(0, Qt.UserRole, n)
                it.setToolTip(1, f"Allowed: {sp.desc}")
                it.setToolTip(2, f"Allowed: {sp.desc}")
                if n in self.pending_menus:
                    it.setText(4, "EDITED")
                    for c in range(5):
                        it.setForeground(c, QColor(T.AMBER))
                        it.setBackground(c, QColor(T.PENDING_BG))
                elif n in PROTECTED_MENUS:
                    it.setText(4, "LOCKED")
                    for c in range(5):
                        it.setForeground(c, QColor("#5b626b"))
                else:
                    it.setForeground(3, QColor(T.DIM))
                gi.addChild(it)
                if n in sel:
                    it.setSelected(True)
            if gi is not None:
                gi.setExpanded(first or bool(flt) or gname.upper() in open_groups)
        self._update_pending()

    def read_menus(self):
        if not self.need_radio():
            return

        def done(res):
            self.menus = res
            self.refresh_menu()
            self.log(f"Read {len(res)} menu items.", "ok")
        self.run_bg("Reading menus", lambda p: self.radio.read_all_menus(p), done)

    def edit_menu(self):
        items = [it for it in self.menu_tw.selectedItems() if it.data(0, Qt.UserRole)]
        if not items:
            return
        n = items[0].data(0, Qt.UserRole)
        if n in PROTECTED_MENUS:
            QMessageBox.information(self, "Locked", f"Menu {n:03d} is locked in this app: {PROTECTED_MENUS[n]}. "
                                                    "Change it on the radio's front panel if you need to.")
            return
        if n not in self.menus:
            QMessageBox.information(self, "Read first", "Read the menu settings from the radio first.")
            return
        d = MenuDialog(self, SPECS[n], self.menus[n], self.pending_menus.get(n, self.menus[n]))
        if d.exec() and d.value is not None:
            self.checkpoint()
            if d.value == self.menus.get(n):
                self.pending_menus.pop(n, None)
            else:
                self.pending_menus[n] = d.value
            self.refresh_menu()

    def discard_menu_edits(self):
        if not self.pending_menus:
            return
        self.checkpoint()
        self.pending_menus.clear()
        self.refresh_menu()

    def write_menus(self):
        if not self.pending_menus:
            QMessageBox.information(self, "Nothing to write", "No edited menu items.")
            return
        if not self.need_writes():
            return
        items = sorted(self.pending_menus.items())
        if not ReviewDialog.ask(self, "Write menu settings", f"Write {len(items)} menu item(s) to the radio?",
                                self._menu_rows(items)):
            return
        self._write([], items)

    # ------------------------------------------------------------------ backup / restore
    def backup_now(self):
        if not self.need_radio():
            return

        def work(progress):
            mems = self.radio.read_all_memories(progress)
            menus = self.radio.read_all_menus(progress)
            return mems, menus, save_backup(make_backup(mems, menus, note="manual backup"))

        def done(res):
            mems, menus, path = res
            self.mems, self.menus = mems, menus
            self.session_backup = self.session_backup or path
            self.refresh_mem()
            self.refresh_menu()
            self._update_last_backup()
            self.log(f"Backup saved: {path}", "ok")
        self.run_bg("Backing up", work, done)

    def open_backups(self):
        BACKUP_DIR.mkdir(exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(BACKUP_DIR)     # noqa: S606  (Windows)
        else:
            self.flash(str(BACKUP_DIR))

    def view_backup(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load backup", str(BACKUP_DIR), "Backup (*.json)")
        if not path:
            return
        data, mems, menus = load_backup(path)
        if self.pending_mems or self.pending_menus:
            if QMessageBox.question(self, "Discard edits", "Loading a backup into the view discards current "
                                    "edits. Continue?") != QMessageBox.Yes:
                return
        self.pending_mems.clear()
        self.pending_menus.clear()
        self._undo.clear()
        self.mems, self.menus = mems, menus
        self.refresh_mem()
        self.refresh_menu()
        self.log(f"Showing backup from {data.get('created')} ({path}). Nothing was sent to the radio. "
                 "Read from radio again before editing.")

    def restore(self):
        if not self.need_writes():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Restore from backup", str(BACKUP_DIR), "Backup (*.json)")
        if not path:
            return
        data, bmems, bmenus = load_backup(path)

        def plan(progress):
            self.ensure_session_backup(progress)
            rm = self.radio.read_all_memories(progress)
            rn = self.radio.read_all_menus(progress)
            return rm, rn, plan_restore(bmems, bmenus, rm, rn)

        def planned(res):
            rm, rn, (mw, nw, notes) = res
            self.mems, self.menus = rm, rn
            self.refresh_mem()
            self.refresh_menu()
            for n in notes:
                self.log(n, "warn")
            if not mw and not nw:
                QMessageBox.information(self, "Restore", "The radio already matches this backup.")
                return
            rows = self._mem_rows(mw) + self._menu_rows([(n, want) for n, _h, want in nw])
            if not ReviewDialog.ask(self, "Restore", f"Restore from {data.get('created')}: {len(mw)} channel(s) "
                                    f"and {len(nw)} menu item(s) will change.", rows, notes):
                return
            self.pending_mems = {m.channel: m for m in mw}
            self.pending_menus = {n: want for n, _h, want in nw}
            self._write(mw, [(n, want) for n, _h, want in nw], label="Restoring")
        self.run_bg("Comparing with backup", plan, planned)


def run():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("FT-991A Manager")
    app.setStyle("Fusion")
    app.setStyleSheet(T.QSS)
    w = MainWindow()
    w.show()
    return app.exec()
