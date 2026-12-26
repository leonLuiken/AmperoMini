"""Custom QPainter rotary knob widget with smooth drag, scroll, fine-mode (Shift), and double-click reset."""

from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPen, QWheelEvent
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class _KnobDial(QWidget):
    valueChanged = Signal(int)

    def __init__(
        self,
        min_val: int = 0,
        max_val: int = 100,
        value: int = 50,
        default_val: int = 50,
        accent_color: str = "#f59e0b",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._min = min_val
        self._max = max_val
        self._value = max(min_val, min(max_val, value))
        self._default = max(min_val, min(max_val, default_val))
        self._accent = QColor(accent_color)
        self._dragging = False
        self._drag_start_y = 0.0
        self._drag_start_val = self._value
        self._hovered = False
        self.setFixedSize(64, 64)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Drag up/down or scroll to adjust • Shift = fine • Double-click = reset")

    @property
    def value(self) -> int:
        return self._value

    def set_accent(self, color: str) -> None:
        self._accent = QColor(color)
        self.update()

    def set_range(self, min_val: int, max_val: int, default_val: int | None = None) -> None:
        self._min = min_val
        self._max = max(min_val, max_val)
        if default_val is not None:
            self._default = max(self._min, min(self._max, default_val))
        self._value = max(self._min, min(self._max, self._value))
        self.update()

    def set_value(self, val: int, emit: bool = False) -> None:
        clamped = max(self._min, min(self._max, int(val)))
        if clamped != self._value:
            self._value = clamped
            self.update()
            if emit:
                self.valueChanged.emit(self._value)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_start_y = event.position().y()
            self._drag_start_val = self._value
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._dragging:
            return
        dy = self._drag_start_y - event.position().y()
        span = max(1, self._max - self._min)
        sensitivity = 180.0
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            sensitivity = 600.0
        delta = (dy / sensitivity) * span
        self.set_value(int(round(self._drag_start_val + delta)), emit=True)
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_value(self._default, emit=True)
            event.accept()

    def wheelEvent(self, event: QWheelEvent) -> None:
        steps = 1 if event.angleDelta().y() > 0 else -1
        span = self._max - self._min
        if span > 300 and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            steps *= max(1, span // 100)
        self.set_value(self._value + steps, emit=True)
        event.accept()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        size = min(self.width(), self.height())
        margin = 7.0
        rect = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
        center = rect.center()
        radius = rect.width() / 2.0

        # Angles: 225 deg (bottom-left) clockwise to -45 deg (bottom-right) = 270 deg sweep
        start_deg = 225.0
        total_sweep = -270.0
        frac = (self._value - self._min) / float(max(1, self._max - self._min))

        # Background arc
        bg_pen = QPen(QColor("#2c3240"), 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(bg_pen)
        p.drawArc(rect, int(start_deg * 16), int(total_sweep * 16))

        # Active value arc
        if frac > 0.0:
            fg_color = self._accent.lighter(115) if self._hovered else self._accent
            fg_pen = QPen(fg_color, 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(fg_pen)
            p.drawArc(rect, int(start_deg * 16), int(total_sweep * frac * 16))

        # Inner metallic knob cap
        inner_r = radius - 7.5
        p.setPen(QPen(QColor("#3d4556" if self._hovered else "#2d3342"), 1.5))
        p.setBrush(QColor("#232732"))
        p.drawEllipse(center, inner_r, inner_r)

        # Pointer indicator line
        angle_deg = start_deg + total_sweep * frac
        angle_rad = math.radians(angle_deg)
        p1 = QPointF(
            center.x() + math.cos(angle_rad) * (inner_r * 0.35),
            center.y() - math.sin(angle_rad) * (inner_r * 0.35),
        )
        p2 = QPointF(
            center.x() + math.cos(angle_rad) * (inner_r - 2.5),
            center.y() - math.sin(angle_rad) * (inner_r - 2.5),
        )
        p.setPen(QPen(QColor("#ffffff"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(p1, p2)
        p.end()


class RotaryKnob(QWidget):
    """Complete rotary knob with parameter title above and live formatted value below."""

    valueChanged = Signal(int)

    def __init__(
        self,
        label: str,
        min_val: int = 0,
        max_val: int = 100,
        value: int = 50,
        default_val: int = 50,
        formatter: Callable[[int], str] | None = None,
        accent_color: str = "#f59e0b",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._formatter = formatter or str

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.title_label = QLabel(label)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: 600;")
        self.title_label.setWordWrap(True)

        self.dial = _KnobDial(min_val, max_val, value, default_val, accent_color=accent_color)
        self.dial.valueChanged.connect(self._on_dial_changed)

        self.value_label = QLabel(self._formatter(self.dial.value))
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.value_label.setStyleSheet("color: #f8fafc; font-size: 11px; font-family: monospace;")

        layout.addWidget(self.title_label)
        layout.addWidget(self.dial, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.value_label)
        self.setFixedWidth(96)

    @property
    def value(self) -> int:
        return self.dial.value

    def set_value(self, val: int, emit: bool = False) -> None:
        self.dial.set_value(val, emit=emit)
        self.value_label.setText(self._formatter(self.dial.value))

    def set_formatter(self, formatter: Callable[[int], str]) -> None:
        self._formatter = formatter
        self.value_label.setText(self._formatter(self.dial.value))

    def set_range(self, min_val: int, max_val: int, default_val: int | None = None) -> None:
        self.dial.set_range(min_val, max_val, default_val)
        self.value_label.setText(self._formatter(self.dial.value))

    def set_accent(self, color: str) -> None:
        self.dial.set_accent(color)

    def _on_dial_changed(self, val: int) -> None:
        self.value_label.setText(self._formatter(val))
        self.valueChanged.emit(val)
