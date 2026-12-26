"""Global Settings & 3-band Global EQ panel with live frequency response graph."""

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
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ...catalog.formatters import val_to_str
from ...catalog.models import GlobalSettings
from ...protocol import constants as C
from ..widgets.eq_graph import GlobalEqGraphWidget
from ..widgets.rotary_knob import RotaryKnob


class GlobalSettingsPanel(QWidget):
    """Global EQ, I/O & USB Audio, Footswitches, and Display/System settings."""

    globalByteChanged = Signal(int, int)     # (sysex_addr, value)
    nocabChanged = Signal(bool, bool)        # (nocab_l, nocab_r)
    globalEqOnChanged = Signal(bool)
    globalEqParamChanged = Signal(int, int)  # (idx 0..7, unbiased_val)
    refreshRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._updating = False
        self._globals = GlobalSettings()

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

        # ---- 1. Global EQ ----
        eq_grp = QGroupBox("Global EQ (3-Band Shelving / Parametric)")
        eq_v = QVBoxLayout(eq_grp)

        eq_top = QHBoxLayout()
        self.btn_eq_on = QPushButton("Global EQ: OFF")
        self.btn_eq_on.setCheckable(True)
        self.btn_eq_on.clicked.connect(self._on_eq_toggled)
        self.btn_eq_reset = QPushButton("Reset Flat")
        self.btn_eq_reset.clicked.connect(self._on_eq_reset)
        self.btn_refresh = QPushButton("Reload Global from Device")
        self.btn_refresh.clicked.connect(self.refreshRequested.emit)
        eq_top.addWidget(self.btn_eq_on)
        eq_top.addWidget(self.btn_eq_reset)
        eq_top.addStretch()
        eq_top.addWidget(self.btn_refresh)
        eq_v.addLayout(eq_top)

        self.eq_graph = GlobalEqGraphWidget()
        eq_v.addWidget(self.eq_graph)

        eq_knobs_row = QHBoxLayout()
        self._eq_knobs: list[RotaryKnob] = []
        knob_colors = ("#38bdf8", "#38bdf8", "#f59e0b", "#f59e0b", "#f59e0b", "#a855f7", "#a855f7", "#22c55e")
        for idx, (label, lo, hi, default, fmt) in enumerate(C.GLOBAL_EQ_SPECS):
            knob = RotaryKnob(
                label=label,
                min_val=lo,
                max_val=hi,
                value=default,
                default_val=default,
                formatter=lambda v, f=fmt: val_to_str(f, v),
                accent_color=knob_colors[idx],
            )
            knob.valueChanged.connect(lambda v, i=idx: self._on_eq_knob(i, v))
            self._eq_knobs.append(knob)
            eq_knobs_row.addWidget(knob)
        eq_v.addLayout(eq_knobs_row)
        layout.addWidget(eq_grp)

        # ---- 2. Audio I/O & USB Audio ----
        io_grp = QGroupBox("Audio I/O, No-CAB && USB Audio")
        io_grid = QGridLayout(io_grp)

        self.input_gain_slider, self.input_gain_lbl = self._make_db_slider(0, 40, -20, C.ADDR_GLOBAL_INPUT)
        self.usb_in_slider, self.usb_in_lbl = self._make_db_slider(0, 40, -20, C.ADDR_USB_INPUT_GAIN)
        self.usb_out_slider, self.usb_out_lbl = self._make_db_slider(0, 26, -20, C.ADDR_GLOBAL_USB_OUT_GAIN)

        self.usb_l_cb = QComboBox(); self.usb_l_cb.addItems(list(C.USB_AUDIO_LABELS))
        self.usb_l_cb.currentIndexChanged.connect(lambda i: self._emit_byte(C.ADDR_GLOBAL_USB_AUDIO_L, i))
        self.usb_r_cb = QComboBox(); self.usb_r_cb.addItems(list(C.USB_AUDIO_LABELS))
        self.usb_r_cb.currentIndexChanged.connect(lambda i: self._emit_byte(C.ADDR_GLOBAL_USB_AUDIO_R, i))

        self.nocab_l_chk = QCheckBox("No-CAB Left")
        self.nocab_r_chk = QCheckBox("No-CAB Right")
        self.nocab_l_chk.toggled.connect(self._on_nocab_toggled)
        self.nocab_r_chk.toggled.connect(self._on_nocab_toggled)

        self.unbal_out_cb = QComboBox(); self.unbal_out_cb.addItems(list(C.OUT_LEVEL_LABELS))
        self.unbal_out_cb.currentIndexChanged.connect(lambda i: self._emit_byte(C.ADDR_GLOBAL_OUTPUT_UNBAL, i))

        io_grid.addWidget(QLabel("Input Level:"), 0, 0); io_grid.addWidget(self.input_gain_slider, 0, 1); io_grid.addWidget(self.input_gain_lbl, 0, 2)
        io_grid.addWidget(QLabel("Output Level:"), 0, 3); io_grid.addWidget(self.unbal_out_cb, 0, 4)
        io_grid.addWidget(QLabel("USB Rec Level:"), 1, 0); io_grid.addWidget(self.usb_in_slider, 1, 1); io_grid.addWidget(self.usb_in_lbl, 1, 2)
        io_grid.addWidget(QLabel("USB Rec L / R:"), 1, 3)
        usb_lr = QHBoxLayout(); usb_lr.addWidget(self.usb_l_cb); usb_lr.addWidget(self.usb_r_cb)
        io_grid.addLayout(usb_lr, 1, 4)
        io_grid.addWidget(QLabel("USB Monitor Level:"), 2, 0); io_grid.addWidget(self.usb_out_slider, 2, 1); io_grid.addWidget(self.usb_out_lbl, 2, 2)
        io_grid.addWidget(QLabel("No-CAB Mode:"), 2, 3)
        nc_row = QHBoxLayout(); nc_row.addWidget(self.nocab_l_chk); nc_row.addWidget(self.nocab_r_chk)
        io_grid.addLayout(nc_row, 2, 4)
        layout.addWidget(io_grp)

        # ---- 3. Footswitches & EXP2 Jack ----
        fs_grp = QGroupBox("Footswitches, External CTRL/EXP2 Jack && Looper FS")
        fs_grid = QGridLayout(fs_grp)

        self.exp2_type_cb = QComboBox(); self.exp2_type_cb.addItems(list(C.EXP2_JACK_LABELS))
        self.exp2_type_cb.currentIndexChanged.connect(lambda i: self._emit_byte(C.ADDR_GLOBAL_EXP2_TYPE, i))
        fs_grid.addWidget(QLabel("EXP2 / FS Jack Mode:"), 0, 0)
        fs_grid.addWidget(self.exp2_type_cb, 0, 1)

        self.bank_presel_chk = QCheckBox("Bank Pre-Select (Wait for Patch Tap)")
        self.bank_presel_chk.toggled.connect(lambda c: self._emit_byte(C.ADDR_GLOBAL_BANK_PRESEL, 1 if c else 0))
        fs_grid.addWidget(self.bank_presel_chk, 0, 2, 1, 2)

        # Ampero Mini active built-in FS slots: FS1 Tap(0), FS1 Hold(1), FS2 Tap(2), FS2 Hold(3), FS1+2(8)
        self._fs_combos: dict[int, QComboBox] = {}
        fs_items = [(0, "FS 1 Tap"), (1, "FS 1 Hold"), (2, "FS 2 Tap"), (3, "FS 2 Hold"), (8, "FS 1 + 2")]
        for i, (slot, lbl) in enumerate(fs_items):
            cb = QComboBox(); cb.addItems(list(C.FS_FUNC_PC_LABELS))
            cb.currentIndexChanged.connect(lambda v, s=slot: self._emit_byte(C.ADDR_GLOBAL_FS_BASE + s, v))
            self._fs_combos[slot] = cb
            r, c = 1 + i // 2, (i % 2) * 2
            fs_grid.addWidget(QLabel(f"{lbl}:"), r, c)
            fs_grid.addWidget(cb, r, c + 1)

        # External FS L / R
        self._ext_fs_combos: list[QComboBox] = []
        ext_labels = ("Ext FS L Tap", "Ext FS L Hold", "Ext FS R Tap", "Ext FS R Hold", "Ext FS L+R")
        for i, lbl in enumerate(ext_labels):
            cb = QComboBox(); cb.addItems(list(C.EXT_FS_FUNC_LABELS))
            cb.currentIndexChanged.connect(lambda v, s=i: self._emit_byte(C.ADDR_GLOBAL_EXT_FS_BASE + s, v))
            self._ext_fs_combos.append(cb)
            r, c = 4 + i // 2, (i % 2) * 2
            fs_grid.addWidget(QLabel(f"{lbl}:"), r, c)
            fs_grid.addWidget(cb, r, c + 1)

        # Looper FS 1..4
        self._looper_fs_combos: list[QComboBox] = []
        for i in range(4):
            cb = QComboBox(); cb.addItems(list(C.LOOPER_FS_LABELS))
            cb.currentIndexChanged.connect(lambda v, s=i: self._emit_byte(C.ADDR_GLOBAL_LOOPER_FS_BASE + s, v))
            self._looper_fs_combos.append(cb)
            r, c = 7 + i // 2, (i % 2) * 2
            fs_grid.addWidget(QLabel(f"Looper FS {i + 1}:"), r, c)
            fs_grid.addWidget(cb, r, c + 1)

        layout.addWidget(fs_grp)

        # ---- 4. Display, MIDI & System ----
        sys_grp = QGroupBox("System, Display && MIDI")
        sys_grid = QGridLayout(sys_grp)

        self.midi_ch_cb = QComboBox()
        self.midi_ch_cb.addItem("Omni (All Channels)")
        for ch in range(1, 17):
            self.midi_ch_cb.addItem(f"Channel {ch}")
        self.midi_ch_cb.currentIndexChanged.connect(lambda i: self._emit_byte(C.ADDR_GLOBAL_MIDI_CHANNEL, i))

        self.skin_cb = QComboBox(); self.skin_cb.addItems(list(C.SKIN_LABELS))
        self.skin_cb.currentIndexChanged.connect(lambda i: self._emit_byte(C.ADDR_GLOBAL_SKIN, i))

        self.lang_cb = QComboBox(); self.lang_cb.addItems(list(C.LANGUAGE_LABELS))
        self.lang_cb.currentIndexChanged.connect(lambda i: self._emit_byte(C.ADDR_GLOBAL_LANGUAGE, i))

        self.disp_mode_cb = QComboBox(); self.disp_mode_cb.addItems(list(C.DISPLAY_MODE_LABELS))
        self.disp_mode_cb.currentIndexChanged.connect(lambda i: self._emit_byte(C.ADDR_GLOBAL_NAME_NUM_SEL, i))

        self.contrast_slider = QSlider(Qt.Orientation.Horizontal)
        self.contrast_slider.setRange(0, 100)
        self.contrast_lbl = QLabel("50")
        self.contrast_slider.valueChanged.connect(self._on_contrast_changed)

        self.backlight_chk = QCheckBox("LCD Backlight On")
        self.backlight_chk.toggled.connect(lambda c: self._emit_byte(C.ADDR_GLOBAL_BRIGHTNESS, 1 if c else 0))

        self.fw_label = QLabel("V2.2")
        self.fw_label.setStyleSheet("font-weight: 700; color: #f59e0b;")

        sys_grid.addWidget(QLabel("USB MIDI Channel:"), 0, 0); sys_grid.addWidget(self.midi_ch_cb, 0, 1)
        sys_grid.addWidget(QLabel("Display Mode:"), 0, 2); sys_grid.addWidget(self.disp_mode_cb, 0, 3)
        sys_grid.addWidget(QLabel("LCD Theme / Skin:"), 1, 0); sys_grid.addWidget(self.skin_cb, 1, 1)
        sys_grid.addWidget(QLabel("Device Language:"), 1, 2); sys_grid.addWidget(self.lang_cb, 1, 3)
        sys_grid.addWidget(QLabel("LCD Contrast:"), 2, 0)
        c_row = QHBoxLayout(); c_row.addWidget(self.contrast_slider); c_row.addWidget(self.contrast_lbl)
        sys_grid.addLayout(c_row, 2, 1)
        sys_grid.addWidget(self.backlight_chk, 2, 2)
        fw_row = QHBoxLayout(); fw_row.addWidget(QLabel("Firmware:")); fw_row.addWidget(self.fw_label); fw_row.addStretch()
        sys_grid.addLayout(fw_row, 2, 3)

        layout.addWidget(sys_grp)
        layout.addStretch()

    def _make_db_slider(self, lo: int, hi: int, offset_db: int, addr: int) -> tuple[QSlider, QLabel]:
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(lo, hi)
        lbl = QLabel("0 dB")
        lbl.setFixedWidth(52)

        def on_val(v: int) -> None:
            db = v + offset_db
            lbl.setText(f"{db:+d} dB" if db > 0 else f"{db} dB")
            self._emit_byte(addr, v)

        sl.valueChanged.connect(on_val)
        return sl, lbl

    def update_from_globals(self, g: GlobalSettings) -> None:
        self._globals = g
        self._updating = True
        try:
            self.btn_eq_on.setChecked(g.global_eq_on)
            self.btn_eq_on.setText("Global EQ: ON" if g.global_eq_on else "Global EQ: OFF")
            for i, knob in enumerate(self._eq_knobs):
                knob.set_value(g.global_eq_params[i], emit=False)
            self.eq_graph.set_eq_state(g.global_eq_on, g.global_eq_params)

            self.input_gain_slider.setValue(g.input_gain)
            self.usb_in_slider.setValue(g.usb_input_gain)
            self.usb_out_slider.setValue(g.usb_out_gain)
            self.usb_l_cb.setCurrentIndex(g.usb_audio_l & 1)
            self.usb_r_cb.setCurrentIndex(g.usb_audio_r & 1)
            self.nocab_l_chk.setChecked(g.nocab_l)
            self.nocab_r_chk.setChecked(g.nocab_r)
            self.unbal_out_cb.setCurrentIndex(g.unbal_output & 1)

            self.exp2_type_cb.setCurrentIndex(min(2, g.exp2_connect_type))
            self.bank_presel_chk.setChecked(g.bank_preselect)
            for slot, cb in self._fs_combos.items():
                if slot < len(g.fs_funcs):
                    cb.setCurrentIndex(min(cb.count() - 1, g.fs_funcs[slot]))
            for i, cb in enumerate(self._ext_fs_combos):
                if i < len(g.ext_fs_funcs):
                    cb.setCurrentIndex(min(cb.count() - 1, g.ext_fs_funcs[i]))
            for i, cb in enumerate(self._looper_fs_combos):
                if i < len(g.looper_fs):
                    cb.setCurrentIndex(min(cb.count() - 1, g.looper_fs[i]))

            self.midi_ch_cb.setCurrentIndex(min(16, g.midi_channel))
            self.skin_cb.setCurrentIndex(min(6, g.skin_type))
            self.lang_cb.setCurrentIndex(min(8, g.language_type))
            self.disp_mode_cb.setCurrentIndex(g.name_num_sel & 1)
            self.contrast_slider.setValue(g.contrast)
            self.contrast_lbl.setText(str(g.contrast))
            self.backlight_chk.setChecked(g.brightness != 0)
            self.fw_label.setText(g.firmware_version)
        finally:
            self._updating = False

    def _emit_byte(self, addr: int, value: int) -> None:
        if not self._updating:
            self.globalByteChanged.emit(addr, value)

    def _on_nocab_toggled(self) -> None:
        if not self._updating:
            self.nocabChanged.emit(self.nocab_l_chk.isChecked(), self.nocab_r_chk.isChecked())

    def _on_contrast_changed(self, val: int) -> None:
        self.contrast_lbl.setText(str(val))
        self._emit_byte(C.ADDR_GLOBAL_CONTRAST, val)

    def _on_eq_toggled(self, checked: bool) -> None:
        self.btn_eq_on.setText("Global EQ: ON" if checked else "Global EQ: OFF")
        self._globals.global_eq_on = checked
        self.eq_graph.set_eq_state(checked, self._globals.global_eq_params)
        if not self._updating:
            self.globalEqOnChanged.emit(checked)

    def _on_eq_knob(self, idx: int, val: int) -> None:
        self._globals.global_eq_params[idx] = val
        self.eq_graph.set_eq_state(self._globals.global_eq_on, self._globals.global_eq_params)
        if not self._updating:
            self.globalEqParamChanged.emit(idx, val)

    def _on_eq_reset(self) -> None:
        for i, (_lbl, _lo, _hi, default, _fmt) in enumerate(C.GLOBAL_EQ_SPECS):
            self._eq_knobs[i].set_value(default, emit=True)
