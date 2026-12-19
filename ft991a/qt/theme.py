"""Colors, fonts and the Qt style sheet for the front-panel look."""
from PySide6.QtGui import QFont, QColor

BG = "#15181c"
PANEL = "#121519"
PANEL_HI = "#2a2e34"
LCD = "#05080b"
TEXT = "#d9dde3"
DIM = "#8a929c"
AMBER = "#ffb43a"
AMBER_DIM = "#d88f1e"
CYAN = "#7fd4ff"
GREEN = "#5fe39a"
RED = "#ff7a6b"
PENDING_BG = "#2a1f08"
SELECT_BG = "#3a2a08"

MONO_FAMILIES = ["Share Tech Mono", "Consolas", "Cascadia Mono", "DejaVu Sans Mono", "Courier New"]
UI_FAMILIES = ["Segoe UI", "Inter", "DejaVu Sans", "Arial"]


def mono(px: int, bold: bool = False) -> QFont:
    f = QFont()
    f.setFamilies(MONO_FAMILIES)
    f.setPixelSize(px)
    f.setBold(bold)
    f.setStyleHint(QFont.Monospace)
    return f


def ui(px: int, weight: int = 500) -> QFont:
    f = QFont()
    f.setFamilies(UI_FAMILIES)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(weight))
    return f


def qc(hex_: str, alpha: int = 255) -> QColor:
    c = QColor(hex_)
    c.setAlpha(alpha)
    return c


QSS = f"""
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; font-family: "Segoe UI", "Inter", sans-serif; font-size: 13px; }}
QToolTip {{ background: #22262b; color: {TEXT}; border: 1px solid #000; padding: 4px; }}

QFrame#topbar, QFrame#knobpanel {{
    background: {PANEL}; border: 1px solid #000; border-radius: 10px;
}}
QFrame#lcd, QFrame#tape {{
    background: {LCD}; border: 2px solid #000; border-radius: 12px;
}}
QLabel#brand {{ font-weight: 700; font-size: 15px; letter-spacing: 2px; }}
QLabel#dim {{ color: {DIM}; }}
QLabel#chip {{ border-radius: 4px; padding: 3px 10px; font-family: Consolas, monospace; font-size: 14px; }}
QLabel#section {{ color: {DIM}; font-size: 11px; font-weight: 600; letter-spacing: 2px; }}

QPushButton {{
    color: {TEXT}; font-weight: 600; letter-spacing: 1px;
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3a3f47, stop:1 #24282e);
    border: 1px solid #0b0c0e; border-top-color: #555b64; border-radius: 6px;
    min-height: 34px; padding: 0 14px;
}}
QPushButton:hover {{ color: #ffffff; border-top-color: #6b727c; }}
QPushButton:pressed {{ background: #1d2025; }}
QPushButton:disabled {{ color: #5b626b; }}
QPushButton:focus {{ border: 1px solid {CYAN}; }}
QPushButton#fkey {{ min-height: 44px; font-size: 13px; letter-spacing: 2px; }}
QPushButton#fkey:checked {{ color: {AMBER}; border-bottom: 3px solid {AMBER}; }}
QPushButton#writes {{ color: #ffb3a8; border-color: #5a1d16; }}
QPushButton#writes:checked {{ color: #7dffb0; border-color: #1d5a33;
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1f4a30, stop:1 #13301f); }}
QPushButton#pending {{ color: #ffc24a; }}
QPushButton#pending:disabled {{ color: #5b626b; }}
QPushButton#small {{ min-height: 28px; padding: 0 10px; font-size: 12px; letter-spacing: 0; }}

QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{
    background: #0d0f12; border: 1px solid #000; border-top-color: #2a2e34; border-radius: 5px;
    padding: 4px 8px; min-height: 24px; selection-background-color: {SELECT_BG};
}}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus {{ border: 1px solid {CYAN}; }}
QComboBox QAbstractItemView {{ background: #0d0f12; border: 1px solid #000; selection-background-color: {SELECT_BG}; }}
QCheckBox {{ spacing: 6px; }}

QTableView, QTreeWidget, QTreeView {{
    background: {LCD}; alternate-background-color: #080b0f; border: none;
    font-family: Consolas, "Cascadia Mono", monospace; font-size: 15px;
    selection-background-color: {SELECT_BG}; selection-color: {AMBER}; gridline-color: transparent;
}}
QTableView::item, QTreeView::item {{ padding: 4px 6px; border: none; }}
QHeaderView::section {{
    background: {LCD}; color: {DIM}; border: none; border-bottom: 1px solid #1a1f25;
    font-family: "Segoe UI", sans-serif; font-size: 11px; font-weight: 600; letter-spacing: 1px; padding: 6px;
}}
QTextEdit#log {{ background: {LCD}; border: 2px solid #000; border-radius: 12px;
    font-family: Consolas, monospace; font-size: 13px; padding: 8px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2b3038; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #2b3038; border-radius: 4px; min-width: 30px; }}
QProgressBar {{ background: #0d0f12; border: 1px solid #000; border-radius: 5px; height: 14px; text-align: center; color: {TEXT}; }}
QProgressBar::chunk {{ background: {AMBER}; border-radius: 4px; }}
QStatusBar {{ color: {DIM}; }}
QMenu {{ background: #1b1e22; border: 1px solid #000; }}
QMenu::item:selected {{ background: {SELECT_BG}; color: {AMBER}; }}
"""
