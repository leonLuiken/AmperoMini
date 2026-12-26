"""Interactive 9-module Ampero Mini signal chain widget with bypass LEDs and drag-and-drop reordering."""

from __future__ import annotations

from PySide6.QtCore import QMimeData, QPoint, Qt, Signal
from PySide6.QtGui import QDrag, QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...catalog.models import FirmwareCatalog, Preset
from ..theme import MODULE_COLORS

MIME_TYPE = "application/x-ampero-module-id"


class _ModuleBlock(QFrame):
    clicked = Signal(int)
    toggled = Signal(int, bool)
    reordered = Signal(int, int)  # (dragged_mod_id, target_mod_id)

    def __init__(self, module_id: int, code: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.module_id = module_id
        self.code = code
        self._enabled = False
        self._selected = False
        self._accent = MODULE_COLORS.get(module_id, "#f59e0b")
        self._drag_start: QPoint | None = None

        self.setFixedSize(102, 74)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 5, 6, 5)
        layout.setSpacing(3)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(4)

        self.code_label = QLabel(code)
        self.code_label.setStyleSheet("font-weight: 700; font-size: 12px; background: transparent; border: none;")

        self.led_btn = QPushButton()
        self.led_btn.setCheckable(True)
        self.led_btn.setFixedSize(16, 16)
        self.led_btn.setToolTip(f"Toggle {code} On/Off")
        self.led_btn.clicked.connect(self._on_led_clicked)

        top_row.addWidget(self.code_label)
        top_row.addStretch()
        top_row.addWidget(self.led_btn)

        self.effect_label = QLabel("---")
        self.effect_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.effect_label.setWordWrap(True)
        self.effect_label.setStyleSheet("font-size: 10px; color: #cbd5e1; background: transparent; border: none;")

        layout.addLayout(top_row)
        layout.addWidget(self.effect_label, stretch=1)
        self._refresh_style()

    def set_state(self, enabled: bool, effect_name: str, selected: bool) -> None:
        self._enabled = enabled
        self._selected = selected
        self.led_btn.blockSignals(True)
        self.led_btn.setChecked(enabled)
        self.led_btn.blockSignals(False)
        short = effect_name if len(effect_name) <= 15 else effect_name[:14] + "…"
        self.effect_label.setText(short)
        self.setToolTip(f"{self.code}: {effect_name}\nClick to edit • Click LED to bypass • Drag to reorder")
        self._refresh_style()

    def _on_led_clicked(self, checked: bool) -> None:
        self._enabled = checked
        self._refresh_style()
        self.toggled.emit(self.module_id, checked)

    def _refresh_style(self) -> None:
        border = "#ffffff" if self._selected else (self._accent if self._enabled else "#2f3644")
        border_w = 2 if self._selected else 1
        bg = "#252b38" if self._enabled else "#171a21"
        title_col = self._accent if self._enabled else "#64748b"
        self.setStyleSheet(
            f"_ModuleBlock {{ background-color: {bg}; border: {border_w}px solid {border}; border-radius: 7px; }}"
        )
        self.code_label.setStyleSheet(
            f"font-weight: 700; font-size: 12px; color: {title_col}; background: transparent; border: none;"
        )
        led_bg = self._accent if self._enabled else "#2c3240"
        self.led_btn.setStyleSheet(
            f"QPushButton {{ background-color: {led_bg}; border: 1px solid #111318; border-radius: 8px; padding: 0; }}"
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.position().toPoint()
            self.clicked.emit(self.module_id)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_start is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        if (event.position().toPoint() - self._drag_start).manhattanLength() >= QApplication.startDragDistance():
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME_TYPE, str(self.module_id).encode("ascii"))
            drag.setMimeData(mime)
            drag.exec(Qt.DropAction.MoveAction)
            self._drag_start = None

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_TYPE):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        raw = bytes(event.mimeData().data(MIME_TYPE)).decode("ascii")
        src_mod = int(raw)
        if src_mod != self.module_id:
            self.reordered.emit(src_mod, self.module_id)
        event.acceptProposedAction()


class SignalChainWidget(QFrame):
    """Horizontal signal chain strip showing all 9 modules in active DSP processing order."""

    moduleSelected = Signal(int)
    moduleToggled = Signal(int, bool)
    chainReordered = Signal(list)  # list[int] of length 9

    def __init__(self, catalog: FirmwareCatalog, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.catalog = catalog
        self._sequence: list[int] = list(range(9))
        self._selected_module: int = 2  # Default to AMP
        self._preset: Preset | None = None

        self.setObjectName("Card")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(4)

        in_lbl = QLabel("IN")
        in_lbl.setStyleSheet("color: #64748b; font-weight: 700; font-size: 11px; padding: 0 4px;")
        outer.addWidget(in_lbl)

        self._chain_container = QHBoxLayout()
        self._chain_container.setContentsMargins(0, 0, 0, 0)
        self._chain_container.setSpacing(3)
        outer.addLayout(self._chain_container, stretch=1)

        out_lbl = QLabel("OUT")
        out_lbl.setStyleSheet("color: #64748b; font-weight: 700; font-size: 11px; padding: 0 4px;")
        outer.addWidget(out_lbl)

        # Quick nudge buttons for keyboard / mouse reordering
        nudge_box = QVBoxLayout()
        nudge_box.setSpacing(3)
        self.btn_left = QPushButton("<")
        self.btn_left.setFixedSize(26, 28)
        self.btn_left.setStyleSheet("padding: 0px; font-weight: 700; font-size: 13px;")
        self.btn_left.setToolTip("Move selected module left in signal chain")
        self.btn_left.clicked.connect(lambda: self._nudge(-1))

        self.btn_right = QPushButton(">")
        self.btn_right.setFixedSize(26, 28)
        self.btn_right.setStyleSheet("padding: 0px; font-weight: 700; font-size: 13px;")
        self.btn_right.setToolTip("Move selected module right in signal chain")
        self.btn_right.clicked.connect(lambda: self._nudge(1))

        nudge_box.addWidget(self.btn_left)
        nudge_box.addWidget(self.btn_right)
        outer.addLayout(nudge_box)

        self._blocks: dict[int, _ModuleBlock] = {}
        for m in self.catalog.modules:
            blk = _ModuleBlock(m.id, m.code)
            blk.clicked.connect(self._on_block_clicked)
            blk.toggled.connect(self.moduleToggled.emit)
            blk.reordered.connect(self._on_block_reordered)
            self._blocks[m.id] = blk

        self._arrows: list[QLabel] = []
        self._rebuild_layout()

    @property
    def selected_module(self) -> int:
        return self._selected_module

    def set_selected_module(self, module_id: int) -> None:
        self._selected_module = module_id
        self._refresh_blocks()

    def update_from_preset(self, preset: Preset) -> None:
        self._preset = preset
        if list(preset.signal_chain) != self._sequence:
            self._sequence = list(preset.signal_chain)
            self._rebuild_layout()
        self._refresh_blocks()

    def _rebuild_layout(self) -> None:
        while self._chain_container.count():
            item = self._chain_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
        self._arrows.clear()

        for i, mod_id in enumerate(self._sequence):
            if i > 0:
                arrow = QLabel("→")
                arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
                arrow.setStyleSheet("color: #475569; font-weight: 700; font-size: 13px;")
                arrow.setFixedWidth(14)
                self._arrows.append(arrow)
                self._chain_container.addWidget(arrow)
            self._chain_container.addWidget(self._blocks[mod_id])

    def _refresh_blocks(self) -> None:
        if self._preset is None:
            return
        for mod_id, blk in self._blocks.items():
            mstate = self._preset.modules[mod_id]
            eff = self.catalog.get_effect_by_pc(mod_id, mstate.pc_encode)
            blk.set_state(
                enabled=mstate.enabled,
                effect_name=self.catalog.display_effect_name(eff),
                selected=(mod_id == self._selected_module),
            )

    def _on_block_clicked(self, mod_id: int) -> None:
        self._selected_module = mod_id
        self._refresh_blocks()
        self.moduleSelected.emit(mod_id)

    def _on_block_reordered(self, src_mod: int, dst_mod: int) -> None:
        seq = list(self._sequence)
        if src_mod not in seq or dst_mod not in seq:
            return
        src_i = seq.index(src_mod)
        dst_i = seq.index(dst_mod)
        seq.pop(src_i)
        seq.insert(dst_i, src_mod)
        self._sequence = seq
        self._rebuild_layout()
        self._refresh_blocks()
        self.chainReordered.emit(list(seq))

    def _nudge(self, delta: int) -> None:
        if self._selected_module not in self._sequence:
            return
        idx = self._sequence.index(self._selected_module)
        new_idx = idx + delta
        if 0 <= new_idx < len(self._sequence):
            seq = list(self._sequence)
            seq[idx], seq[new_idx] = seq[new_idx], seq[idx]
            self._sequence = seq
            self._rebuild_layout()
            self._refresh_blocks()
            self.chainReordered.emit(list(seq))
