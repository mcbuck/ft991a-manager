"""Custom-painted front-panel widgets: frequency display, meter, dial, knobs, band strip."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, Signal, QRectF, QPointF, QTimer, QSize
from PySide6.QtGui import QPainter, QColor, QPen, QRadialGradient, QFontMetricsF
from PySide6.QtWidgets import QWidget, QSizePolicy

from ..bands import BANDS, band_for
from . import theme as T


# --------------------------------------------------------------------------- frequency
class FrequencyDisplay(QWidget):
    """Big glowing 7-digit-style readout. Scroll over a digit to tune that digit.

    Signals:
      tuneRequested(int hz)   wheel over a digit
      editRequested()         double-click (type a frequency)
    """
    tuneRequested = Signal(int)
    editRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hz: int | None = None
        self.dimmed = False
        self.setMinimumHeight(110)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setToolTip("Scroll over a digit to tune it. Double-click to type a frequency.")
        self._digit_rects: list[tuple[QRectF, int]] = []
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("Frequency")

    def sizeHint(self):
        return QSize(600, 116)

    def set_hz(self, hz: int | None, dimmed: bool = False):
        if hz != self.hz or dimmed != self.dimmed:
            self.hz, self.dimmed = hz, dimmed
            self.setAccessibleDescription(self._text_main() + self._text_hz() + " MHz")
            self.update()

    def _text_main(self):
        if self.hz is None:
            return "---.---."
        mhz, rest = divmod(self.hz, 1_000_000)
        return f"{mhz}.{rest // 1000:03d}."

    def _text_hz(self):
        return "---" if self.hz is None else f"{self.hz % 1000:03d}"

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        h = self.height()
        big, small = T.mono(int(h * 0.86)), T.mono(int(h * 0.50))
        fm_big, fm_small = QFontMetricsF(big), QFontMetricsF(small)
        main, hz = self._text_main(), self._text_hz()
        base = h * 0.84
        color = QColor(T.AMBER) if not self.dimmed else QColor("#8a6a30")
        color2 = QColor(T.AMBER_DIM) if not self.dimmed else QColor("#6e5428")

        # unlit "8" ghost segments behind the digits, like a real LCD
        p.setFont(big)
        p.setPen(QColor(255, 180, 58, 11))
        ghost = "".join("8" if c.isdigit() or c == "-" else c for c in main)
        p.drawText(QPointF(0, base), ghost)

        # glow: a few soft offset passes, then the crisp text
        x = 0.0
        self._digit_rects = []
        for layer in range(4):
            alpha = (22, 30, 45, 255)[layer]
            spread = (6, 4, 2, 0)[layer]
            for dx, dy in ((spread, 0), (-spread, 0), (0, spread), (0, -spread)) if spread else ((0, 0),):
                c1 = QColor(color); c1.setAlpha(alpha)
                c2 = QColor(color2); c2.setAlpha(alpha)
                p.setFont(big); p.setPen(c1)
                p.drawText(QPointF(dx, base + dy), main)
                p.setFont(small); p.setPen(c2)
                p.drawText(QPointF(fm_big.horizontalAdvance(main) + dx, base + dy), hz)

        # digit hit boxes, for wheel tuning
        if self.hz is not None:
            text = main + hz
            place = [c for c in text if c.isdigit()]
            n = len(place)
            x = 0.0
            idx = 0
            for i, c in enumerate(text):
                f = fm_big if i < len(main) else fm_small
                w = f.horizontalAdvance(c)
                if c.isdigit():
                    power = n - 1 - idx
                    self._digit_rects.append((QRectF(x, 0, w, h), 10 ** power))
                    idx += 1
                x += w
        end = fm_big.horizontalAdvance(main) + fm_small.horizontalAdvance(hz) + 12
        p.setFont(T.mono(22))
        p.setPen(QColor(T.DIM))
        p.drawText(QPointF(end, base), "MHz")

    def wheelEvent(self, e):
        if self.hz is None:
            return
        notches = e.angleDelta().y() / 120
        if not notches:
            return
        pos = e.position()
        step = 1000
        for r, power in self._digit_rects:
            if r.contains(pos):
                step = power
                break
        self.tuneRequested.emit(int(self.hz + round(notches) * step))
        e.accept()

    def mouseDoubleClickEvent(self, _e):
        self.editRequested.emit()

    def keyPressEvent(self, e):
        if self.hz is not None and e.key() in (Qt.Key_Up, Qt.Key_Down):
            self.tuneRequested.emit(self.hz + (1000 if e.key() == Qt.Key_Up else -1000))
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.editRequested.emit()
        else:
            super().keyPressEvent(e)


# --------------------------------------------------------------------------- meter
class SegmentMeter(QWidget):
    """30-segment bar meter with a scale and peak hold. value is raw 0-255."""

    SCALES = {
        "S": (["S1", "3", "5", "7", "9", "+20", "+40", "+60 dB"], 130 / 255),
        "PO": (["0", "25", "50", "75", "100 W"], 1.0),
        "SWR": (["1", "1.5", "2", "3", "∞"], 1.0),
        "ALC": (["0", "", "", "", "MAX"], 1.0),
        "COMP": (["0", "5", "10", "15", "20 dB"], 1.0),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind = "S"
        self.value = 0
        self.peak = 0.0
        self.segments = 30
        self.setMinimumHeight(44)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._decay = QTimer(self)
        self._decay.timeout.connect(self._tick)
        self._decay.start(80)

    def sizeHint(self):
        return QSize(600, 46)

    def set_value(self, raw: int, kind: str | None = None):
        if kind and kind != self.kind:
            self.kind, self.peak = kind, 0
        self.value = max(0, min(255, int(raw)))
        self.peak = max(self.peak, self.value)
        self.update()

    def _tick(self):
        if self.peak > self.value:
            self.peak = max(self.value, self.peak - 6)
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        labels, red_from = self.SCALES.get(self.kind, self.SCALES["S"])
        p.setFont(T.mono(13))
        n = len(labels)
        for i, lab in enumerate(labels):
            x = i / (n - 1) * (w - 1)
            frac = i / (n - 1)
            p.setPen(QColor(T.RED) if self.kind == "S" and frac > red_from + 0.01 else QColor(T.DIM))
            fm = QFontMetricsF(p.font())
            tw = fm.horizontalAdvance(lab)
            tx = min(max(0, x - tw / 2), w - tw)
            p.drawText(QPointF(tx, 13), lab)
        gap = 3
        top, bh = 20, h - 22
        sw = (w - gap * (self.segments - 1)) / self.segments
        lit = round(self.value / 255 * self.segments)
        peak_seg = round(self.peak / 255 * self.segments) - 1
        red_seg = int(red_from * self.segments) if self.kind == "S" else int(0.8 * self.segments)
        for i in range(self.segments):
            r = QRectF(i * (sw + gap), top, sw, bh)
            if i < lit or i == peak_seg:
                c = QColor(T.GREEN if i < red_seg else T.RED)
                if i == peak_seg and i >= lit:
                    c.setAlpha(150)
            else:
                c = QColor("#14191e")
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(r, 2, 2)


# --------------------------------------------------------------------------- dial
class Dial(QWidget):
    """The big tuning knob. Scroll or drag around it; emits stepped(+n / -n)."""
    stepped = Signal(int)

    DEG_PER_STEP = 9.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.angle = 0.0
        self._drag_last: float | None = None
        self._acc = 0.0
        self.setMinimumSize(200, 200)
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip("Main dial: scroll, or drag around it, to tune VFO-A")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("Main tuning dial")

    def sizeHint(self):
        return QSize(230, 230)

    def _turn(self, steps: int):
        if steps:
            self.angle = (self.angle + steps * self.DEG_PER_STEP) % 360
            self.update()
            self.stepped.emit(steps)

    def wheelEvent(self, e):
        n = round(e.angleDelta().y() / 120)
        self._turn(n)
        e.accept()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Up, Qt.Key_Right):
            self._turn(1)
        elif e.key() in (Qt.Key_Down, Qt.Key_Left):
            self._turn(-1)
        elif e.key() == Qt.Key_PageUp:
            self._turn(10)
        elif e.key() == Qt.Key_PageDown:
            self._turn(-10)
        else:
            super().keyPressEvent(e)

    def _pos_angle(self, pos):
        c = QPointF(self.width() / 2, self.height() / 2)
        return math.degrees(math.atan2(pos.y() - c.y(), pos.x() - c.x()))

    def mousePressEvent(self, e):
        self._drag_last = self._pos_angle(e.position())
        self._acc = 0.0
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._drag_last is None:
            return
        a = self._pos_angle(e.position())
        d = a - self._drag_last
        if d > 180:
            d -= 360
        elif d < -180:
            d += 360
        self._drag_last = a
        self._acc += d
        steps = int(self._acc / self.DEG_PER_STEP)
        if steps:
            self._acc -= steps * self.DEG_PER_STEP
            self._turn(steps)

    def mouseReleaseEvent(self, _e):
        self._drag_last = None
        self.setCursor(Qt.OpenHandCursor)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height()) - 8
        c = QPointF(self.width() / 2, self.height() / 2)
        R = side / 2
        # shadow
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 120))
        p.drawEllipse(c + QPointF(0, 6), R, R)
        # knurled outer ring
        p.setBrush(QColor("#1a1d21"))
        p.setPen(QPen(QColor("#000"), 3))
        p.drawEllipse(c, R, R)
        p.save()
        p.translate(c)
        p.rotate(self.angle)
        pen = QPen(QColor("#2f343b"), 2.2)
        p.setPen(pen)
        for i in range(90):
            p.rotate(4)
            p.drawLine(QPointF(R * 0.80, 0), QPointF(R * 0.96, 0))
        p.restore()
        # inner knob
        r2 = R * 0.70
        g = QRadialGradient(c + QPointF(-r2 * 0.3, -r2 * 0.35), r2 * 1.4)
        g.setColorAt(0, QColor("#4b5159"))
        g.setColorAt(0.7, QColor("#16191d"))
        p.setBrush(g)
        p.setPen(QPen(QColor("#000"), 2))
        p.drawEllipse(c, r2, r2)
        # spinner dimple
        a = math.radians(self.angle - 90)
        d = QPointF(math.cos(a), math.sin(a)) * (r2 * 0.62)
        g2 = QRadialGradient(c + d + QPointF(-3, -3), r2 * 0.2)
        g2.setColorAt(0, QColor("#2a2e34"))
        g2.setColorAt(1, QColor("#0d0f12"))
        p.setBrush(g2)
        p.setPen(Qt.NoPen)
        p.drawEllipse(c + d, r2 * 0.17, r2 * 0.17)
        if self.hasFocus():
            p.setPen(QPen(QColor(T.CYAN), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(c, R + 2, R + 2)


# --------------------------------------------------------------------------- small knob
class Knob(QWidget):
    """Small knob (AF / RF / SQL). Scroll or drag up/down; valueCommitted after a pause."""
    valueCommitted = Signal(int)

    def __init__(self, label: str, maximum: int = 255, parent=None):
        super().__init__(parent)
        self.label, self.maximum = label, maximum
        self.value: int | None = None
        self._drag_y = None
        self._commit = QTimer(self)
        self._commit.setSingleShot(True)
        self._commit.setInterval(250)
        self._commit.timeout.connect(lambda: self.valueCommitted.emit(self.value))
        self.setFixedSize(84, 100)
        self.setToolTip(f"{label}: scroll or drag up and down")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(label)
        self.user_active = False

    def set_value(self, v: int | None):
        if self._commit.isActive() or self._drag_y is not None:
            return       # don't fight the user while they turn it
        self.value = v
        self.update()

    def _change(self, delta):
        if self.value is None:
            return
        self.value = max(0, min(self.maximum, self.value + delta))
        self.update()
        self._commit.start()

    def wheelEvent(self, e):
        self._change(round(e.angleDelta().y() / 120) * max(1, self.maximum // 50))
        e.accept()

    def keyPressEvent(self, e):
        step = max(1, self.maximum // 50)
        if e.key() in (Qt.Key_Up, Qt.Key_Right):
            self._change(step)
        elif e.key() in (Qt.Key_Down, Qt.Key_Left):
            self._change(-step)
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e):
        self._drag_y = e.position().y()

    def mouseMoveEvent(self, e):
        if self._drag_y is None:
            return
        dy = self._drag_y - e.position().y()
        if abs(dy) >= 2:
            self._drag_y = e.position().y()
            self._change(int(dy * self.maximum / 150) or (1 if dy > 0 else -1))

    def mouseReleaseEvent(self, _e):
        self._drag_y = None

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(self.width() / 2, 36)
        r = 30
        # scale arc ticks
        p.setPen(QPen(QColor("#3a4048"), 2))
        for i in range(11):
            a = math.radians(135 + i * 27)
            p.drawLine(c + QPointF(math.cos(a), math.sin(a)) * (r + 3),
                       c + QPointF(math.cos(a), math.sin(a)) * (r + 7))
        g = QRadialGradient(c + QPointF(-9, -10), r * 1.5)
        g.setColorAt(0, QColor("#5a6069"))
        g.setColorAt(0.7, QColor("#1d2025"))
        p.setBrush(g)
        p.setPen(QPen(QColor("#000"), 2))
        p.drawEllipse(c, r, r)
        if self.value is not None:
            frac = self.value / self.maximum
            a = math.radians(135 + frac * 270)
            p.setPen(QPen(QColor(T.AMBER), 4, Qt.SolidLine, Qt.RoundCap))
            u = QPointF(math.cos(a), math.sin(a))
            p.drawLine(c + u * (r * 0.45), c + u * (r * 0.85))
        if self.hasFocus():
            p.setPen(QPen(QColor(T.CYAN), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(c, r + 9, r + 9)
        p.setPen(QColor("#b7bec7"))
        p.setFont(T.ui(11, 600))
        txt = self.label if self.value is None else f"{self.label} {self.value}"
        p.drawText(QRectF(0, 76, self.width(), 20), Qt.AlignCenter, txt)


# --------------------------------------------------------------------------- band strip
class BandStrip(QWidget):
    """A row of the ham bands; the band you're on lights up. Click a band to jump there."""
    bandClicked = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hz: int | None = None
        self.setMinimumHeight(40)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self._hover = -1
        self.setToolTip("Click a band to tune VFO-A to it (needs writes allowed)")

    def sizeHint(self):
        return QSize(600, 42)

    def set_hz(self, hz):
        if hz != self.hz:
            self.hz = hz
            self.update()

    def _rects(self):
        n = len(BANDS)
        gap = 4
        w = (self.width() - gap * (n - 1)) / n
        return [QRectF(i * (w + gap), 0, w, self.height() - 1) for i in range(n)]

    def mouseMoveEvent(self, e):
        h = next((i for i, r in enumerate(self._rects()) if r.contains(e.position())), -1)
        if h != self._hover:
            self._hover = h
            self.update()

    def leaveEvent(self, _e):
        self._hover = -1
        self.update()

    def mousePressEvent(self, e):
        for i, r in enumerate(self._rects()):
            if r.contains(e.position()):
                self.bandClicked.emit(BANDS[i])
                return

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cur = band_for(self.hz)
        p.setFont(T.mono(14))
        for i, (b, r) in enumerate(zip(BANDS, self._rects())):
            on = cur is not None and b.name == cur.name
            col = QColor(b.color)
            if on:
                bg = QColor(col); bg.setAlpha(60)
                p.setBrush(bg)
                p.setPen(QPen(col, 1.5))
            else:
                p.setBrush(QColor("#0d1014" if i != self._hover else "#181c22"))
                p.setPen(QPen(QColor("#000"), 1))
            p.drawRoundedRect(r, 5, 5)
            # position marker inside the current band
            if on and self.hz is not None:
                frac = (self.hz - b.lo_hz) / max(1, b.hi_hz - b.lo_hz)
                x = r.left() + 4 + frac * (r.width() - 8)
                p.setPen(QPen(QColor(T.AMBER), 2))
                p.drawLine(QPointF(x, r.bottom() - 7), QPointF(x, r.bottom() - 2))
            txt = QColor(b.color) if on else QColor("#9aa3ad")
            p.setPen(txt)
            p.drawText(r.adjusted(0, -3, 0, -3), Qt.AlignCenter, b.name)


class Led(QWidget):
    """Little status lamp."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.color = QColor("#3a3f47")
        self.setFixedSize(14, 14)

    def set_color(self, hex_or_none):
        self.color = QColor(hex_or_none or "#3a3f47")
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        glow = QColor(self.color); glow.setAlpha(90)
        p.setPen(Qt.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QPointF(7, 7), 7, 7)
        p.setBrush(self.color)
        p.drawEllipse(QPointF(7, 7), 4.5, 4.5)
