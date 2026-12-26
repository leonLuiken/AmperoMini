"""CTRL 1/2/3 matrix, EXP1/EXP2 targets & curves, and Quick Access Knobs 1..3 configuration panel."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...catalog.models import FirmwareCatalog, Preset
from ...protocol import constants as C


class CtrlExpPanel(QWidget):
    """Per-preset CTRL switches, EXP1/EXP2 parameter assignments, and Quick Access Knobs."""

    ctrlAssignChanged = Signal(int, int)            # (module_id, bitmask 0..7)
    ctrlFunChanged = Signal(int)                    # 0=CTRL, 1=Tap
    ctrlLedChanged = Signal(bool)
    ctrlTriggered = Signal(int)                     # 1..3
    volPositionChanged = Signal(bool)               # post?
    expModeChanged = Signal(int, int)               # (exp_idx 0..1, mode 0=Vol/1=Para)
    expTargetChanged = Signal(int, int, int, int, int)  # (exp_idx, target_idx, mod_pc, eff_pc, param_idx)
    expRangeChanged = Signal(int, int, int, int, int)   # (exp_idx, target_idx, min, max, curve)
    exp1VolRangeChanged = Signal(int, int, int)         # (min, max, curve)
    knobChanged = Signal(int, int, int, int)            # (knob_idx 0..2, mod_pc, eff_pc, param_idx)

    def __init__(self, catalog: FirmwareCatalog, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.catalog = catalog
        self._preset: Preset | None = None
        self._updating = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        scroll.setWidget(content)

        # ---- 1. CTRL 1/2/3 Assignments ----
        ctrl_grp = QGroupBox("CTRL Footswitch Assignments (CTRL 1 / 2 / 3)")
        ctrl_v = QVBoxLayout(ctrl_grp)

        top_ctrl = QHBoxLayout()
        top_ctrl.addWidget(QLabel("CTRL Mode:"))
        self.ctrl_fun_combo = QComboBox()
        self.ctrl_fun_combo.addItems(list(C.CTRL_FUN_LABELS))
        self.ctrl_fun_combo.currentIndexChanged.connect(lambda i: not self._updating and self.ctrlFunChanged.emit(i))
        top_ctrl.addWidget(self.ctrl_fun_combo)

        self.ctrl_led_chk = QCheckBox("CTRL LED Active")
        self.ctrl_led_chk.toggled.connect(lambda c: not self._updating and self.ctrlLedChanged.emit(c))
        top_ctrl.addWidget(self.ctrl_led_chk)
        top_ctrl.addStretch()

        for num in (1, 2, 3):
            b = QPushButton(f"Trigger CTRL {num}")
            b.clicked.connect(lambda _=False, n=num: self.ctrlTriggered.emit(n))
            top_ctrl.addWidget(b)
        ctrl_v.addLayout(top_ctrl)

        matrix = QGridLayout()
        matrix.addWidget(QLabel("Module"), 0, 0)
        for m_idx, name in enumerate(C.MODULE_NAMES):
            lbl = QLabel(name)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet("font-weight: 700; color: #f59e0b;")
            matrix.addWidget(lbl, 0, m_idx + 1)

        self._ctrl_checks: list[list[QCheckBox]] = [[None] * 9 for _ in range(3)]  # type: ignore
        for c_idx in range(3):
            matrix.addWidget(QLabel(f"CTRL {c_idx + 1}"), c_idx + 1, 0)
            for m_idx in range(9):
                chk = QCheckBox()
                chk.toggled.connect(lambda _c, m=m_idx: self._on_ctrl_matrix_toggled(m))
                self._ctrl_checks[c_idx][m_idx] = chk
                matrix.addWidget(chk, c_idx + 1, m_idx + 1, alignment=Qt.AlignmentFlag.AlignCenter)
        ctrl_v.addLayout(matrix)
        layout.addWidget(ctrl_grp)

        # ---- 2. Volume Pedal & EXP1/EXP2 Modes ----
        exp_mode_grp = QGroupBox("Expression Pedal Mode && Volume Pedal Range")
        em_grid = QGridLayout(exp_mode_grp)
        self.exp1_mode_combo = QComboBox()
        self.exp1_mode_combo.addItems(list(C.EXP_MODE_LABELS))
        self.exp1_mode_combo.currentIndexChanged.connect(lambda i: not self._updating and self.expModeChanged.emit(0, i))

        self.exp2_mode_combo = QComboBox()
        self.exp2_mode_combo.addItems(list(C.EXP_MODE_LABELS))
        self.exp2_mode_combo.currentIndexChanged.connect(lambda i: not self._updating and self.expModeChanged.emit(1, i))

        self.vol_pos_combo = QComboBox()
        self.vol_pos_combo.addItems(list(C.VOL_POS_LABELS))
        self.vol_pos_combo.currentIndexChanged.connect(
            lambda i: not self._updating and self.volPositionChanged.emit(i == 1)
        )

        self.vol_min_spin = QSpinBox(); self.vol_min_spin.setRange(0, 100)
        self.vol_max_spin = QSpinBox(); self.vol_max_spin.setRange(0, 100)
        self.vol_curve_combo = QComboBox(); self.vol_curve_combo.addItems(list(C.EXP_CURVE_LABELS))
        for w in (self.vol_min_spin, self.vol_max_spin):
            w.valueChanged.connect(self._on_vol_range_changed)
        self.vol_curve_combo.currentIndexChanged.connect(self._on_vol_range_changed)

        em_grid.addWidget(QLabel("EXP 1 Mode:"), 0, 0); em_grid.addWidget(self.exp1_mode_combo, 0, 1)
        em_grid.addWidget(QLabel("EXP 2 Mode (Ext Jack):"), 0, 2); em_grid.addWidget(self.exp2_mode_combo, 0, 3)
        em_grid.addWidget(QLabel("Vol Pedal Pos:"), 0, 4); em_grid.addWidget(self.vol_pos_combo, 0, 5)
        em_grid.addWidget(QLabel("Vol Min (%):"), 1, 0); em_grid.addWidget(self.vol_min_spin, 1, 1)
        em_grid.addWidget(QLabel("Vol Max (%):"), 1, 2); em_grid.addWidget(self.vol_max_spin, 1, 3)
        em_grid.addWidget(QLabel("Vol Curve:"), 1, 4); em_grid.addWidget(self.vol_curve_combo, 1, 5)
        layout.addWidget(exp_mode_grp)

        # ---- 3. EXP1 & EXP2 Parameter Targets (4 each) ----
        self._exp_rows: list[tuple[QComboBox, QComboBox, QSpinBox, QSpinBox, QComboBox]] = []
        for exp_idx, title in ((0, "EXP 1 Targets (MIDI CC 11)"), (1, "EXP 2 Targets (External EXP Jack)")):
            grp = QGroupBox(title)
            grid = QGridLayout(grp)
            for col, hdr in enumerate(("Slot", "Target Module", "Parameter", "Min %", "Max %", "Curve")):
                lbl = QLabel(hdr)
                lbl.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 600;")
                grid.addWidget(lbl, 0, col)
            for t_idx in range(4):
                slot_idx = exp_idx * 4 + t_idx
                mod_cb = QComboBox(); mod_cb.addItems(list(C.EXP_TARGET_PC_LABELS))
                param_cb = QComboBox()
                min_sp = QSpinBox(); min_sp.setRange(0, 100)
                max_sp = QSpinBox(); max_sp.setRange(0, 100)
                curve_cb = QComboBox(); curve_cb.addItems(list(C.EXP_CURVE_LABELS))

                mod_cb.currentIndexChanged.connect(lambda _i, e=exp_idx, t=t_idx: self._on_exp_target_changed(e, t, True))
                param_cb.currentIndexChanged.connect(lambda _i, e=exp_idx, t=t_idx: self._on_exp_target_changed(e, t, False))
                min_sp.valueChanged.connect(lambda _v, e=exp_idx, t=t_idx: self._on_exp_range_changed(e, t))
                max_sp.valueChanged.connect(lambda _v, e=exp_idx, t=t_idx: self._on_exp_range_changed(e, t))
                curve_cb.currentIndexChanged.connect(lambda _i, e=exp_idx, t=t_idx: self._on_exp_range_changed(e, t))

                self._exp_rows.append((mod_cb, param_cb, min_sp, max_sp, curve_cb))
                grid.addWidget(QLabel(f"Target {t_idx + 1}"), t_idx + 1, 0)
                grid.addWidget(mod_cb, t_idx + 1, 1)
                grid.addWidget(param_cb, t_idx + 1, 2)
                grid.addWidget(min_sp, t_idx + 1, 3)
                grid.addWidget(max_sp, t_idx + 1, 4)
                grid.addWidget(curve_cb, t_idx + 1, 5)
            layout.addWidget(grp)

        # ---- 4. Quick Access Knobs 1..3 ----
        knob_grp = QGroupBox("Quick Access Knobs 1–3")
        k_grid = QGridLayout(knob_grp)
        self._knob_rows: list[tuple[QComboBox, QComboBox]] = []
        for k_idx in range(3):
            mod_cb = QComboBox(); mod_cb.addItems(list(C.KNOB_FUNC_PC_LABELS))
            param_cb = QComboBox()
            mod_cb.currentIndexChanged.connect(lambda _i, k=k_idx: self._on_knob_changed(k, True))
            param_cb.currentIndexChanged.connect(lambda _i, k=k_idx: self._on_knob_changed(k, False))
            self._knob_rows.append((mod_cb, param_cb))
            k_grid.addWidget(QLabel(f"Knob {k_idx + 1}:"), k_idx, 0)
            k_grid.addWidget(mod_cb, k_idx, 1)
            k_grid.addWidget(QLabel("Parameter:"), k_idx, 2)
            k_grid.addWidget(param_cb, k_idx, 3)
        layout.addWidget(knob_grp)
        layout.addStretch()

    def update_from_preset(self, preset: Preset) -> None:
        self._preset = preset
        self._updating = True
        try:
            self.ctrl_fun_combo.setCurrentIndex(min(1, preset.ctrl_fun))
            self.ctrl_led_chk.setChecked(preset.ctrl_led != 0)
            for m_idx in range(9):
                mask = preset.ctrl_assign[m_idx]
                for c_idx in range(3):
                    self._ctrl_checks[c_idx][m_idx].setChecked(bool(mask & (1 << c_idx)))

            self.exp1_mode_combo.setCurrentIndex(preset.exp_targets[0] & 1)
            self.exp2_mode_combo.setCurrentIndex(preset.exp_targets[1] & 1)
            self.vol_pos_combo.setCurrentIndex(preset.vol_position & 1)
            self.vol_min_spin.setValue(preset.exp1_vol_min)
            self.vol_max_spin.setValue(preset.exp1_vol_max)
            self.vol_curve_combo.setCurrentIndex(min(2, preset.exp1_vol_curve))

            for slot_idx in range(8):
                slot = preset.exp_slots[slot_idx]
                mod_cb, param_cb, min_sp, max_sp, curve_cb = self._exp_rows[slot_idx]
                mod_cb.setCurrentIndex(min(9, slot.module_pc))
                self._fill_param_combo(param_cb, slot.module_pc - 1 if slot.module_pc >= 1 else None, slot.param_idx)
                min_sp.setValue(slot.min_val)
                max_sp.setValue(slot.max_val)
                curve_cb.setCurrentIndex(min(2, slot.curve))

            for k_idx in range(3):
                knob = preset.knobs[k_idx]
                mod_cb, param_cb = self._knob_rows[k_idx]
                mod_cb.setCurrentIndex(min(11, knob.module_pc))
                self._fill_param_combo(param_cb, knob.module_pc - 3 if knob.module_pc >= 3 else None, knob.param_idx)
        finally:
            self._updating = False

    def _fill_param_combo(self, combo: QComboBox, module_id: int | None, selected_idx: int) -> None:
        combo.clear()
        if module_id is None or self._preset is None or not (0 <= module_id < 9):
            combo.addItem("—")
            combo.setEnabled(False)
            return
        mstate = self._preset.modules[module_id]
        eff = self.catalog.get_effect_by_pc(module_id, mstate.pc_encode)
        combo.setEnabled(True)
        for p in eff.params:
            combo.addItem(f"{p.index + 1}. {p.name}", p.index)
        combo.setCurrentIndex(max(0, min(len(eff.params) - 1, selected_idx)))

    def _on_ctrl_matrix_toggled(self, module_id: int) -> None:
        if self._updating:
            return
        mask = 0
        for c_idx in range(3):
            if self._ctrl_checks[c_idx][module_id].isChecked():
                mask |= 1 << c_idx
        self.ctrlAssignChanged.emit(module_id, mask)

    def _on_vol_range_changed(self) -> None:
        if self._updating:
            return
        self.exp1VolRangeChanged.emit(
            self.vol_min_spin.value(),
            self.vol_max_spin.value(),
            self.vol_curve_combo.currentIndex(),
        )

    def _on_exp_target_changed(self, exp_idx: int, target_idx: int, module_changed: bool) -> None:
        if self._updating or self._preset is None:
            return
        mod_cb, param_cb, _min, _max, _curve = self._exp_rows[exp_idx * 4 + target_idx]
        mod_pc = mod_cb.currentIndex()
        if module_changed:
            self._updating = True
            self._fill_param_combo(param_cb, mod_pc - 1 if mod_pc >= 1 else None, 0)
            self._updating = False
        eff_pc = self._preset.modules[mod_pc - 1].pc_encode if mod_pc >= 1 else 0
        p_idx = param_cb.currentIndex() if mod_pc >= 1 else 0
        self.expTargetChanged.emit(exp_idx, target_idx, mod_pc, eff_pc, p_idx)

    def _on_exp_range_changed(self, exp_idx: int, target_idx: int) -> None:
        if self._updating:
            return
        _mod, _param, min_sp, max_sp, curve_cb = self._exp_rows[exp_idx * 4 + target_idx]
        self.expRangeChanged.emit(exp_idx, target_idx, min_sp.value(), max_sp.value(), curve_cb.currentIndex())

    def _on_knob_changed(self, knob_idx: int, module_changed: bool) -> None:
        if self._updating or self._preset is None:
            return
        mod_cb, param_cb = self._knob_rows[knob_idx]
        mod_pc = mod_cb.currentIndex()
        if module_changed:
            self._updating = True
            self._fill_param_combo(param_cb, mod_pc - 3 if mod_pc >= 3 else None, 0)
            self._updating = False
        eff_pc = self._preset.modules[mod_pc - 3].pc_encode if mod_pc >= 3 else 0
        p_idx = param_cb.currentIndex() if mod_pc >= 3 else 0
        self.knobChanged.emit(knob_idx, mod_pc, eff_pc, p_idx)
