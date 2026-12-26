"""Effect module editor panel: category/effect picker, rotary knobs, discrete combos, and tempo-sync toggles."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...catalog.models import EffectSpec, FirmwareCatalog, ParameterSpec, Preset
from ..theme import MODULE_COLORS
from ..widgets.rotary_knob import RotaryKnob


class ModuleEditorPanel(QWidget):
    """Edits the currently selected signal-chain module (bypass, effect type, and all parameters)."""

    moduleToggled = Signal(int, bool)
    effectChanged = Signal(int, int)            # (module_id, pc_encode)
    paramChanged = Signal(int, int, int, int)   # (module_id, pc_encode, param_idx, mcu_val)
    resetDefaultsRequested = Signal(int)        # (module_id)

    def __init__(self, catalog: FirmwareCatalog, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.catalog = catalog
        self._preset: Preset | None = None
        self._module_id: int = 2  # AMP
        self._effect_items: list[EffectSpec] = []
        self._param_widgets: dict[int, QWidget] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        # Header card: module badge, power button, category filter, effect selector, reset
        header = QFrame()
        header.setObjectName("Card")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(12, 10, 12, 10)
        h_layout.setSpacing(10)

        self.module_badge = QLabel("AMP")
        self.module_badge.setFixedWidth(56)
        self.module_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.module_badge.setStyleSheet(
            "font-weight: 800; font-size: 14px; padding: 6px; border-radius: 6px; background: #ef4444; color: #fff;"
        )

        self.btn_power = QPushButton("ON")
        self.btn_power.setCheckable(True)
        self.btn_power.setFixedWidth(68)
        self.btn_power.clicked.connect(self._on_power_clicked)

        self.category_combo = QComboBox()
        self.category_combo.setMinimumWidth(130)
        self.category_combo.currentTextChanged.connect(self._populate_effect_combo)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search effect...")
        self.search_edit.setMaximumWidth(160)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._populate_effect_combo)

        self.effect_combo = QComboBox()
        self.effect_combo.setMinimumWidth(220)
        self.effect_combo.currentIndexChanged.connect(self._on_effect_combo_changed)

        self.btn_defaults = QPushButton("Reset Defaults")
        self.btn_defaults.clicked.connect(lambda: self.resetDefaultsRequested.emit(self._module_id))

        h_layout.addWidget(self.module_badge)
        h_layout.addWidget(self.btn_power)
        h_layout.addWidget(QLabel("Category:"))
        h_layout.addWidget(self.category_combo)
        h_layout.addWidget(self.search_edit)
        h_layout.addWidget(QLabel("Model:"))
        h_layout.addWidget(self.effect_combo, stretch=1)
        h_layout.addWidget(self.btn_defaults)
        root.addWidget(header)

        # Scrollable parameter grid
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        self.params_container = QWidget()
        self.params_grid = QGridLayout(self.params_container)
        self.params_grid.setContentsMargins(8, 8, 8, 8)
        self.params_grid.setSpacing(14)
        self.params_grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        scroll.setWidget(self.params_container)
        root.addWidget(scroll, stretch=1)

        # Hint footer
        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: #64748b; font-size: 11px;")
        root.addWidget(self.info_label)

    def set_context(self, preset: Preset, module_id: int) -> None:
        self._preset = preset
        self._module_id = module_id
        mod = self.catalog.get_module(module_id)
        mstate = preset.modules[module_id]
        accent = MODULE_COLORS.get(module_id, "#f59e0b")

        self.module_badge.setText(mod.code)
        self.module_badge.setStyleSheet(
            f"font-weight: 800; font-size: 14px; padding: 6px; border-radius: 6px; "
            f"background: {accent}; color: #111318;"
        )

        self.btn_power.blockSignals(True)
        self.btn_power.setChecked(mstate.enabled)
        self.btn_power.setText("ON" if mstate.enabled else "OFF")
        self.btn_power.blockSignals(False)

        # Populate categories for this module
        cats: list[str] = ["All"]
        for e in mod.effects:
            if e.category not in cats:
                cats.append(e.category)
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItems(cats)
        self.category_combo.blockSignals(False)

        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)

        self._populate_effect_combo()
        self._rebuild_params()

    def refresh_values(self) -> None:
        """Update power/parameter widgets in place without rebuilding the effect picker."""
        if self._preset is None:
            return
        mstate = self._preset.modules[self._module_id]
        self.btn_power.blockSignals(True)
        self.btn_power.setChecked(mstate.enabled)
        self.btn_power.setText("ON" if mstate.enabled else "OFF")
        self.btn_power.blockSignals(False)
        self._rebuild_params()

    def _populate_effect_combo(self) -> None:
        if self._preset is None:
            return
        mod = self.catalog.get_module(self._module_id)
        mstate = self._preset.modules[self._module_id]
        cat = self.category_combo.currentText()
        query = self.search_edit.text().strip().lower()

        filtered = [
            e
            for e in mod.effects
            if (cat in ("", "All") or e.category == cat)
            and (not query or query in self.catalog.display_effect_name(e).lower() or query in e.category.lower())
        ]
        # Ensure current effect stays visible even if filtered out unless search is active
        cur_eff = self.catalog.get_effect_by_pc(self._module_id, mstate.pc_encode)
        if not query and cur_eff not in filtered:
            filtered.insert(0, cur_eff)

        self._effect_items = filtered
        self.effect_combo.blockSignals(True)
        self.effect_combo.clear()
        sel_idx = 0
        for idx, eff in enumerate(filtered):
            label = f"{self.catalog.display_effect_name(eff)}   [{eff.category}]"
            self.effect_combo.addItem(label, eff.pc_encode)
            if eff.pc_encode == mstate.pc_encode:
                sel_idx = idx
        if filtered:
            self.effect_combo.setCurrentIndex(sel_idx)
        self.effect_combo.blockSignals(False)

    def _rebuild_params(self) -> None:
        while self.params_grid.count():
            item = self.params_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._param_widgets.clear()

        if self._preset is None:
            return
        mstate = self._preset.modules[self._module_id]
        eff = self.catalog.get_effect_by_pc(self._module_id, mstate.pc_encode)
        accent = MODULE_COLORS.get(self._module_id, "#f59e0b")

        cols = 5
        for idx, pspec in enumerate(eff.params):
            row, col = divmod(idx, cols)
            val = mstate.params[idx] if idx < len(mstate.params) else pspec.default
            synced = eff.is_param_synced(idx, mstate.params)
            widget = self._make_param_widget(eff, pspec, val, synced, accent)
            self._param_widgets[idx] = widget
            self.params_grid.addWidget(widget, row, col, alignment=Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        warn = ""
        if self._module_id == 1 and eff.pc_encode in (0x0080, 0x0081):
            warn = "  •  Note: Firmware PC_Encode 0x0080/0x0081 uses bit 7; save full preset if live USB switch is ignored."
        self.info_label.setText(
            f"Module {self.catalog.get_module(self._module_id).code} • {self.catalog.display_effect_name(eff)} "
            f"(PC ID 0x{eff.pc_encode:04X}, MCU #{eff.mcu_id}, {len(eff.params)} params){warn}"
        )

    def _make_param_widget(
        self, eff: EffectSpec, pspec: ParameterSpec, val: int, synced: bool, accent: str
    ) -> QWidget:
        choices = pspec.choices(synced=synced)
        # Boolean toggle (Off/On or 2-state Sync toggle)
        if choices is not None and len(choices) == 2 and pspec.max_val == 1 and not synced:
            box = QFrame()
            box.setObjectName("Card")
            box.setFixedWidth(116)
            v = QVBoxLayout(box)
            v.setContentsMargins(8, 10, 8, 10)
            v.setSpacing(8)
            lbl = QLabel(pspec.name)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #cbd5e1; border: none;")
            btn = QPushButton(choices[1] if val else choices[0])
            btn.setCheckable(True)
            btn.setChecked(val != 0)
            btn.clicked.connect(
                lambda checked, p=pspec, b=btn, ch=choices: self._on_toggle_param(eff, p, 1 if checked else 0, b, ch)
            )
            v.addWidget(lbl)
            v.addWidget(btn)
            return box

        # Discrete dropdown (Mic Type, Mode, Key, Scale, Subdivision when Sync=ON, etc.)
        if choices is not None and (synced or len(choices) <= 16):
            box = QFrame()
            box.setObjectName("Card")
            box.setFixedWidth(134)
            v = QVBoxLayout(box)
            v.setContentsMargins(8, 10, 8, 10)
            v.setSpacing(6)
            lbl = QLabel(f"{pspec.name} (Sync)" if synced else pspec.name)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #cbd5e1; border: none;")
            combo = QComboBox()
            combo.addItems(list(choices))
            combo.setCurrentIndex(max(0, min(len(choices) - 1, val)))
            combo.currentIndexChanged.connect(lambda idx, p=pspec: self._emit_param(eff, p, idx))
            v.addWidget(lbl)
            v.addWidget(combo)
            return box

        # Continuous rotary knob
        knob = RotaryKnob(
            label=pspec.name,
            min_val=pspec.min_val,
            max_val=pspec.effective_max(synced=synced),
            value=val,
            default_val=pspec.default,
            formatter=lambda v, p=pspec, s=synced: p.format_value(v, synced=s),
            accent_color=accent,
        )
        knob.valueChanged.connect(lambda v, p=pspec: self._emit_param(eff, p, v))
        return knob

    def _on_power_clicked(self, checked: bool) -> None:
        self.btn_power.setText("ON" if checked else "OFF")
        self.moduleToggled.emit(self._module_id, checked)

    def _on_effect_combo_changed(self, idx: int) -> None:
        if idx < 0 or idx >= len(self._effect_items):
            return
        pc_encode = self._effect_items[idx].pc_encode
        self.effectChanged.emit(self._module_id, pc_encode)

    def _on_toggle_param(
        self, eff: EffectSpec, pspec: ParameterSpec, val: int, btn: QPushButton, choices: tuple[str, ...]
    ) -> None:
        btn.setText(choices[1] if val else choices[0])
        self._emit_param(eff, pspec, val)
        if pspec.is_sync_toggle:
            # Rebuild parameter widgets so the linked Rate/Time control switches between ms/0..100 and 1/1..1/16!
            self._rebuild_params()

    def _emit_param(self, eff: EffectSpec, pspec: ParameterSpec, val: int) -> None:
        self.paramChanged.emit(self._module_id, eff.pc_encode, pspec.index, val)
