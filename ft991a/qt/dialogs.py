"""Dialogs: edit a memory channel, edit a menu item, and review changes before writing."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QLineEdit,
                               QComboBox, QSpinBox, QCheckBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QHeaderView, QMessageBox, QDoubleSpinBox,
                               QAbstractItemView)

from ..cat import normalize_menu_value, check_menu_value, RadioError
from ..memory import MemoryChannel, MODES, MODE_CODES, SHIFTS, TONE_MODES, channel_label
from ..menu_info import MenuSpec
from . import theme as T


def _buttons(dlg, ok_text="OK"):
    row = QHBoxLayout()
    row.addStretch(1)
    ok = QPushButton(ok_text)
    ok.setDefault(True)
    cancel = QPushButton("Cancel")
    ok.clicked.connect(dlg.accept)
    cancel.clicked.connect(dlg.reject)
    row.addWidget(ok)
    row.addWidget(cancel)
    return row, ok


class MemoryDialog(QDialog):
    def __init__(self, parent, ch: int, mc: MemoryChannel | None):
        super().__init__(parent)
        self.setWindowTitle(f"Memory channel {channel_label(ch)}")
        self.ch = ch
        self.result_mc: MemoryChannel | None = None
        mc = mc or MemoryChannel(channel=ch, freq_hz=14_200_000, mode="2")
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.tag = QLineEdit(mc.tag)
        self.tag.setMaxLength(12)
        self.freq = QDoubleSpinBox()
        self.freq.setDecimals(6)
        self.freq.setRange(0.03, 470.0)
        self.freq.setSingleStep(0.001)
        self.freq.setValue(mc.freq_hz / 1e6)
        self.freq.setSuffix(" MHz")
        self.mode = QComboBox(); self.mode.addItems(list(MODES.values())); self.mode.setCurrentText(mc.mode_name)
        self.shift = QComboBox(); self.shift.addItems(list(SHIFTS.values())); self.shift.setCurrentText(SHIFTS[mc.shift])
        self.tone = QComboBox(); self.tone.addItems(list(TONE_MODES.values())); self.tone.setCurrentText(TONE_MODES[mc.tone_mode])
        self.clar = QSpinBox(); self.clar.setRange(-9999, 9999); self.clar.setValue(mc.clar_offset); self.clar.setSuffix(" Hz")
        self.rx = QCheckBox("RX clarifier on"); self.rx.setChecked(mc.rx_clar)
        self.tx = QCheckBox("TX clarifier on"); self.tx.setChecked(mc.tx_clar)
        form.addRow("Tag (max 12)", self.tag)
        form.addRow("Frequency", self.freq)
        form.addRow("Mode", self.mode)
        form.addRow("Repeater shift", self.shift)
        form.addRow("Tone squelch", self.tone)
        form.addRow("Clarifier offset", self.clar)
        form.addRow("", self.rx)
        form.addRow("", self.tx)
        lay.addLayout(form)
        note = QLabel("Tone frequency / DCS code and offset size can't be set per channel over CAT.")
        note.setObjectName("dim"); note.setWordWrap(True)
        lay.addWidget(note)
        row, _ = _buttons(self)
        lay.addLayout(row)

    def accept(self):
        try:
            mc = MemoryChannel(
                channel=self.ch, tag=self.tag.text().rstrip(),
                freq_hz=round(self.freq.value() * 1e6),
                mode=MODE_CODES[self.mode.currentText()],
                shift={s: k for k, s in SHIFTS.items()}[self.shift.currentText()],
                tone_mode={s: k for k, s in TONE_MODES.items()}[self.tone.currentText()],
                clar_offset=self.clar.value(), rx_clar=self.rx.isChecked(), tx_clar=self.tx.isChecked())
            mc.validate()
        except Exception as e:      # noqa: BLE001
            QMessageBox.warning(self, "Invalid", str(e))
            return
        self.result_mc = mc
        super().accept()


class MenuDialog(QDialog):
    """Edit one EX item with a dropdown or number box; raw text as a fallback."""

    def __init__(self, parent, sp: MenuSpec, radio_val: str, cur: str):
        super().__init__(parent)
        self.setWindowTitle(f"Menu {sp.n:03d} {sp.name}")
        self.sp, self.radio_val = sp, radio_val
        self.value: str | None = None
        lay = QVBoxLayout(self)
        h = QLabel(f"{sp.n:03d}  {sp.name}")
        h.setFont(T.ui(16, 700))
        lay.addWidget(h)
        g = QLabel(sp.group); g.setObjectName("section")
        lay.addWidget(g)
        lay.addWidget(QLabel(f"Radio now: <b>{sp.label_for(radio_val)}</b>  "
                             f"<span style='color:{T.DIM}'>(raw {radio_val})</span>"))
        self.editor = None
        if sp.kind == "choice":
            self.editor = QComboBox()
            for code, lab in sp.choices:
                self.editor.addItem(lab, code)
            try:
                i = self.editor.findData(int(cur))
                if i >= 0:
                    self.editor.setCurrentIndex(i)
            except ValueError:
                pass
        elif sp.kind == "range":
            self.editor = QSpinBox()
            self.editor.setRange(sp.lo, sp.hi)
            self.editor.setSingleStep(sp.step)
            if sp.unit:
                self.editor.setSuffix(" " + sp.unit)
            try:
                self.editor.setValue(int(cur))
            except ValueError:
                pass
        else:
            self.editor = QLineEdit(cur)
        lay.addWidget(self.editor)
        d = QLabel(f"Allowed: {sp.desc}")
        d.setObjectName("dim"); d.setWordWrap(True)
        lay.addWidget(d)
        row, _ = _buttons(self)
        lay.addLayout(row)
        self.editor.setFocus()
        self.resize(460, self.sizeHint().height())

    def _raw(self) -> str:
        e = self.editor
        if isinstance(e, QComboBox):
            text = str(e.currentData())
        elif isinstance(e, QSpinBox):
            v = e.value()
            text = (f"{v:+d}" if self.radio_val[:1] in "+-" else str(v))
        else:
            text = e.text()
        return normalize_menu_value(text, self.radio_val)

    def accept(self):
        val = self._raw()
        try:
            check_menu_value(self.sp.n, val, self.radio_val)
        except RadioError as e:
            QMessageBox.warning(self, "Invalid", str(e))
            return
        self.value = val
        super().accept()


class ReviewDialog(QDialog):
    """Side-by-side diff of what will change: item | radio now | will become."""

    def __init__(self, parent, title: str, heading: str, rows, notes=(), ok_text="Write to radio"):
        """rows: list of (item, now, new) strings."""
        super().__init__(parent)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        h = QLabel(heading)
        h.setFont(T.ui(15, 700))
        h.setWordWrap(True)
        lay.addWidget(h)
        t = QTableWidget(len(rows), 3)
        t.setHorizontalHeaderLabels(["ITEM", "RADIO NOW", "WILL BECOME"])
        t.verticalHeader().hide()
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionMode(QAbstractItemView.NoSelection)
        t.setShowGrid(False)
        t.setFocusPolicy(Qt.NoFocus)
        for r, (item, now, new) in enumerate(rows):
            a, b, c = QTableWidgetItem(item), QTableWidgetItem(now), QTableWidgetItem(new)
            b.setForeground(QColor(T.DIM))
            c.setForeground(QColor(T.AMBER))
            c.setBackground(QColor(T.PENDING_BG))
            for col, it in enumerate((a, b, c)):
                t.setItem(r, col, it)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        lay.addWidget(t, 1)
        for n in notes:
            lab = QLabel("Note: " + n)
            lab.setWordWrap(True)
            lab.setStyleSheet(f"color: {T.AMBER_DIM}")
            lay.addWidget(lab)
        row, ok = _buttons(self, ok_text)
        lay.addLayout(row)
        self.resize(900, min(640, 160 + 34 * max(3, len(rows)) + 24 * len(notes)))

    @classmethod
    def ask(cls, parent, title, heading, rows, notes=(), ok_text="Write to radio") -> bool:
        return cls(parent, title, heading, rows, notes, ok_text).exec() == QDialog.Accepted
