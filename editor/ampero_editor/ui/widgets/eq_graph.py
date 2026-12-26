"""Live QPainter frequency response graph for the Ampero Mini 3-band Global EQ."""

from __future__ import annotations

import cmath
import math
from typing import Sequence

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ...catalog.formatters import global_eq_freq_hz

FS = 44100.0


def _biquad_mag_db(b0: float, b1: float, b2: float, a0: float, a1: float, a2: float, freq: float) -> float:
    w = 2.0 * math.pi * freq / FS
    z1 = cmath.exp(-1j * w)
    z2 = z1 * z1
    num = b0 + b1 * z1 + b2 * z2
    den = a0 + a1 * z1 + a2 * z2
    mag = abs(num / den) if abs(den) > 1e-12 else 1.0
    return 20.0 * math.log10(max(1e-6, mag))


def _low_shelf_db(freq: float, fc: float, gain_db: float) -> float:
    if abs(gain_db) < 0.05:
        return 0.0
    a = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * max(20.0, min(18000.0, fc)) / FS
    cos_w = math.cos(w0)
    sin_w = math.sin(w0)
    alpha = sin_w / math.sqrt(2.0)
    sq = 2.0 * math.sqrt(a) * alpha
    b0 = a * ((a + 1) - (a - 1) * cos_w + sq)
    b1 = 2 * a * ((a - 1) - (a + 1) * cos_w)
    b2 = a * ((a + 1) - (a - 1) * cos_w - sq)
    a0 = (a + 1) + (a - 1) * cos_w + sq
    a1 = -2 * ((a - 1) + (a + 1) * cos_w)
    a2 = (a + 1) + (a - 1) * cos_w - sq
    return _biquad_mag_db(b0, b1, b2, a0, a1, a2, freq)


def _high_shelf_db(freq: float, fc: float, gain_db: float) -> float:
    if abs(gain_db) < 0.05:
        return 0.0
    a = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * max(20.0, min(18000.0, fc)) / FS
    cos_w = math.cos(w0)
    sin_w = math.sin(w0)
    alpha = sin_w / math.sqrt(2.0)
    sq = 2.0 * math.sqrt(a) * alpha
    b0 = a * ((a + 1) + (a - 1) * cos_w + sq)
    b1 = -2 * a * ((a - 1) + (a + 1) * cos_w)
    b2 = a * ((a + 1) + (a - 1) * cos_w - sq)
    a0 = (a + 1) - (a - 1) * cos_w + sq
    a1 = 2 * ((a - 1) - (a + 1) * cos_w)
    a2 = (a + 1) - (a - 1) * cos_w - sq
    return _biquad_mag_db(b0, b1, b2, a0, a1, a2, freq)


def _peaking_db(freq: float, fc: float, q: float, gain_db: float) -> float:
    if abs(gain_db) < 0.05:
        return 0.0
    a = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * max(20.0, min(18000.0, fc)) / FS
    cos_w = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * max(0.1, q))
    b0 = 1.0 + alpha * a
    b1 = -2.0 * cos_w
    b2 = 1.0 - alpha * a
    a0 = 1.0 + alpha / a
    a1 = -2.0 * cos_w
    a2 = 1.0 - alpha / a
    return _biquad_mag_db(b0, b1, b2, a0, a1, a2, freq)


class GlobalEqGraphWidget(QWidget):
    """Displays the 3-band Global EQ frequency response curve (20 Hz – 20 kHz, ±15 dB)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._enabled = False
        self._params = [100, 12, 1000, 6, 12, 1040, 12, 50]
        self.setMinimumHeight(150)

    def set_eq_state(self, enabled: bool, params: Sequence[int]) -> None:
        self._enabled = enabled
        self._params = list(params[:8])
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        ml, mr, mt, mb = 38, 14, 12, 22
        pw, ph = max(10, w - ml - mr), max(10, h - mt - mb)

        p.fillRect(0, 0, w, h, QColor("#111318"))
        p.setPen(QPen(QColor("#2b303b"), 1))
        p.drawRoundedRect(ml, mt, pw, ph, 4, 4)

        log_min = math.log10(20.0)
        log_max = math.log10(20000.0)

        def x_of(freq: float) -> float:
            t = (math.log10(max(20.0, min(20000.0, freq))) - log_min) / (log_max - log_min)
            return ml + t * pw

        def y_of(db: float) -> float:
            clamped = max(-15.0, min(15.0, db))
            return mt + (1.0 - (clamped + 15.0) / 30.0) * ph

        # Grid lines (dB)
        p.setFont(self.font())
        for db in (-12, -6, 0, 6, 12):
            y = y_of(db)
            col = QColor("#3f4758") if db == 0 else QColor("#20242e")
            p.setPen(QPen(col, 1))
            p.drawLine(QPointF(ml, y), QPointF(ml + pw, y))
            p.setPen(QColor("#64748b"))
            p.drawText(2, int(y) + 4, f"{db:+d}")

        # Grid lines (Hz)
        for freq, label in ((50, "50"), (100, "100"), (250, "250"), (500, "500"), (1000, "1k"), (2000, "2k"), (5000, "5k"), (10000, "10k")):
            x = x_of(freq)
            p.setPen(QPen(QColor("#20242e"), 1))
            p.drawLine(QPointF(x, mt), QPointF(x, mt + ph))
            p.setPen(QColor("#64748b"))
            p.drawText(int(x) - 12, h - 5, label)

        # Compute total EQ curve
        lo_f = global_eq_freq_hz(self._params[0])
        lo_g = self._params[1] - 12.0
        mid_f = global_eq_freq_hz(self._params[2])
        mid_q = (self._params[3] + 1) / 10.0
        mid_g = self._params[4] - 12.0
        hi_f = global_eq_freq_hz(self._params[5])
        hi_g = self._params[6] - 12.0

        path = QPainterPath()
        steps = 140
        for i in range(steps + 1):
            t = i / steps
            f = 10.0 ** (log_min + t * (log_max - log_min))
            db = _low_shelf_db(f, lo_f, lo_g) + _peaking_db(f, mid_f, mid_q, mid_g) + _high_shelf_db(f, hi_f, hi_g)
            pt = QPointF(x_of(f), y_of(db))
            if i == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)

        curve_color = QColor("#22c55e") if self._enabled else QColor("#64748b")
        p.setPen(QPen(curve_color, 2.2))
        p.drawPath(path)

        # Band frequency markers
        for fc, g_db, col in ((lo_f, lo_g, "#38bdf8"), (mid_f, mid_g, "#f59e0b"), (hi_f, hi_g, "#a855f7")):
            c = QColor(col) if self._enabled else QColor("#475569")
            p.setBrush(c)
            p.setPen(QPen(QColor("#111318"), 1.5))
            p.drawEllipse(QPointF(x_of(fc), y_of(g_db)), 4.5, 4.5)

        p.end()
