"""Drum Machine (100 styles), Looper transport, and Tuner control deck."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...catalog.models import FirmwareCatalog, GlobalSettings
from ..widgets.rotary_knob import RotaryKnob


class ToolsPanel(QWidget):
    """Live controls for Drum Machine, Looper, and Chromatic Tuner."""

    # Drum
    drumScreenToggled = Signal(bool)
    drumPlayToggled = Signal(bool)
    drumStyleChanged = Signal(int)
    drumVolumeChanged = Signal(int)
    drumTempoChanged = Signal(int)
    drumLooperSyncToggled = Signal(bool)
    bpmSyncToggled = Signal(bool)

    # Looper
    looperScreenToggled = Signal(bool)
    looperRecOverdub = Signal()
    looperPlayStop = Signal(bool)
    looperHalfSpeed = Signal(bool)
    looperReverse = Signal(bool)
    looperClear = Signal()
    looperRecLevelChanged = Signal(int)
    looperLoopLevelChanged = Signal(int)
    looperPrePostChanged = Signal(bool)

    # Tuner
    tunerToggled = Signal(bool)
    tunerRefPitchChanged = Signal(int)

    def __init__(self, catalog: FirmwareCatalog, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.catalog = catalog
        self._updating = False

        root = QHBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        # ---- Left Column: Drum Machine ----
        drum_grp = QGroupBox("Drum Machine (100 Styles)")
        d_v = QVBoxLayout(drum_grp)

        d_top = QHBoxLayout()
        self.btn_drum_play = QPushButton("▶  PLAY DRUMS")
        self.btn_drum_play.setCheckable(True)
        self.btn_drum_play.setProperty("accent", True)
        self.btn_drum_play.setMinimumHeight(38)
        self.btn_drum_play.clicked.connect(self._on_drum_play)

        self.btn_drum_screen = QPushButton("Drum LCD")
        self.btn_drum_screen.setCheckable(True)
        self.btn_drum_screen.clicked.connect(lambda c: not self._updating and self.drumScreenToggled.emit(c))
        d_top.addWidget(self.btn_drum_play, stretch=1)
        d_top.addWidget(self.btn_drum_screen)
        d_v.addLayout(d_top)

        d_ctrl = QHBoxLayout()
        self.drum_vol_knob = RotaryKnob("Drum Vol", 0, 99, 50, 50, accent_color="#f59e0b")
        self.drum_vol_knob.valueChanged.connect(lambda v: not self._updating and self.drumVolumeChanged.emit(v))
        d_ctrl.addWidget(self.drum_vol_knob)

        bpm_box = QVBoxLayout()
        bpm_row = QHBoxLayout()
        bpm_row.addWidget(QLabel("Tempo (BPM):"))
        self.drum_bpm_spin = QSpinBox()
        self.drum_bpm_spin.setRange(40, 250)
        self.drum_bpm_spin.setValue(120)
        self.drum_bpm_spin.valueChanged.connect(lambda v: not self._updating and self.drumTempoChanged.emit(v))
        bpm_row.addWidget(self.drum_bpm_spin)
        bpm_box.addLayout(bpm_row)

        self.chk_drum_loop_sync = QCheckBox("Drum ↔ Looper Sync")
        self.chk_drum_loop_sync.toggled.connect(lambda c: not self._updating and self.drumLooperSyncToggled.emit(c))
        self.chk_bpm_sync = QCheckBox("Sync Drum BPM with Patch Tempo")
        self.chk_bpm_sync.toggled.connect(lambda c: not self._updating and self.bpmSyncToggled.emit(c))
        bpm_box.addWidget(self.chk_drum_loop_sync)
        bpm_box.addWidget(self.chk_bpm_sync)
        d_ctrl.addLayout(bpm_box, stretch=1)
        d_v.addLayout(d_ctrl)

        self.drum_search = QLineEdit()
        self.drum_search.setPlaceholderText("Filter 100 drum styles (Rock, Funk, Jazz, 8-Beat)...")
        self.drum_search.setClearButtonEnabled(True)
        self.drum_search.textChanged.connect(self._populate_drum_styles)
        d_v.addWidget(self.drum_search)

        self.drum_list = QListWidget()
        self.drum_list.setAlternatingRowColors(True)
        self.drum_list.currentItemChanged.connect(self._on_drum_style_selected)
        d_v.addWidget(self.drum_list, stretch=1)
        root.addWidget(drum_grp, stretch=3)

        # ---- Right Column: Looper + Tuner ----
        right_col = QVBoxLayout()
        right_col.setSpacing(12)

        # Looper
        loop_grp = QGroupBox("Looper (Up to 50s Stereo / 100s Mono)")
        l_v = QVBoxLayout(loop_grp)

        l_top = QHBoxLayout()
        self.btn_looper_screen = QPushButton("Open Looper Screen on Device")
        self.btn_looper_screen.setCheckable(True)
        self.btn_looper_screen.clicked.connect(lambda c: self.looperScreenToggled.emit(c))
        l_top.addWidget(self.btn_looper_screen)
        l_v.addLayout(l_top)

        t_row = QHBoxLayout()
        btn_rec = QPushButton("●  REC / OVERDUB")
        btn_rec.setProperty("danger", True)
        btn_rec.setMinimumHeight(42)
        btn_rec.clicked.connect(self.looperRecOverdub.emit)

        btn_play = QPushButton("▶  PLAY")
        btn_play.setMinimumHeight(42)
        btn_play.clicked.connect(lambda: self.looperPlayStop.emit(True))

        btn_stop = QPushButton("■  STOP")
        btn_stop.setMinimumHeight(42)
        btn_stop.clicked.connect(lambda: self.looperPlayStop.emit(False))

        btn_clear = QPushButton("✕  CLEAR")
        btn_clear.setMinimumHeight(42)
        btn_clear.clicked.connect(self.looperClear.emit)

        for b in (btn_rec, btn_play, btn_stop, btn_clear):
            t_row.addWidget(b)
        l_v.addLayout(t_row)

        mod_row = QHBoxLayout()
        self.btn_half = QPushButton("1/2 SPEED")
        self.btn_half.setCheckable(True)
        self.btn_half.clicked.connect(self.looperHalfSpeed.emit)

        self.btn_rev = QPushButton("REVERSE")
        self.btn_rev.setCheckable(True)
        self.btn_rev.clicked.connect(self.looperReverse.emit)

        self.btn_pre = QPushButton("Position: POST")
        self.btn_pre.setCheckable(True)
        self.btn_pre.clicked.connect(self._on_looper_pre)

        for b in (self.btn_half, self.btn_rev, self.btn_pre):
            mod_row.addWidget(b)
        l_v.addLayout(mod_row)

        k_row = QHBoxLayout()
        self.looper_rec_knob = RotaryKnob("Rec Level", 0, 99, 50, 50, accent_color="#ef4444")
        self.looper_rec_knob.valueChanged.connect(self.looperRecLevelChanged.emit)
        self.looper_play_knob = RotaryKnob("Loop Level", 0, 99, 50, 50, accent_color="#3b82f6")
        self.looper_play_knob.valueChanged.connect(self.looperLoopLevelChanged.emit)
        k_row.addStretch()
        k_row.addWidget(self.looper_rec_knob)
        k_row.addSpacing(24)
        k_row.addWidget(self.looper_play_knob)
        k_row.addStretch()
        l_v.addLayout(k_row)

        loop_note = QLabel("Note: Changing Pre/Post clears the active loop buffer (firmware behavior).")
        loop_note.setStyleSheet("color: #64748b; font-size: 11px;")
        loop_note.setWordWrap(True)
        l_v.addWidget(loop_note)
        right_col.addWidget(loop_grp)

        # Tuner
        tuner_grp = QGroupBox("Chromatic Tuner")
        tu_v = QVBoxLayout(tuner_grp)
        tu_row = QHBoxLayout()
        self.btn_tuner = QPushButton("TUNER: OFF")
        self.btn_tuner.setCheckable(True)
        self.btn_tuner.setMinimumHeight(42)
        self.btn_tuner.clicked.connect(self._on_tuner_toggled)

        self.ref_pitch_spin = QSpinBox()
        self.ref_pitch_spin.setRange(435, 447)
        self.ref_pitch_spin.setSuffix(" Hz")
        self.ref_pitch_spin.setValue(440)
        self.ref_pitch_spin.valueChanged.connect(lambda hz: not self._updating and self.tunerRefPitchChanged.emit(hz))

        tu_row.addWidget(self.btn_tuner, stretch=1)
        tu_row.addWidget(QLabel("Ref Pitch:"))
        tu_row.addWidget(self.ref_pitch_spin)
        tu_v.addLayout(tu_row)

        tuner_note = QLabel(
            "Tuner note & cent offset are rendered directly on the Ampero Mini LCD "
            "(firmware does not stream live pitch telemetry over USB-MIDI)."
        )
        tuner_note.setStyleSheet("color: #64748b; font-size: 11px;")
        tuner_note.setWordWrap(True)
        tu_v.addWidget(tuner_note)
        right_col.addWidget(tuner_grp)
        right_col.addStretch()

        root.addLayout(right_col, stretch=2)
        self._selected_style = 0
        self._populate_drum_styles()

    def update_from_globals(self, g: GlobalSettings) -> None:
        self._updating = True
        try:
            self.btn_drum_play.setChecked(g.drum_playing)
            self.btn_drum_play.setText("■  STOP DRUMS" if g.drum_playing else "▶  PLAY DRUMS")
            self.drum_vol_knob.set_value(g.drum_volume, emit=False)
            self.drum_bpm_spin.setValue(g.drum_tempo)
            self.chk_drum_loop_sync.setChecked(g.drum_looper_sync)
            self.chk_bpm_sync.setChecked(g.bpm_sync)
            self._selected_style = g.drum_style
            self._select_style_in_list(g.drum_style)

            self.btn_tuner.setChecked(g.tuner_on)
            self.btn_tuner.setText("TUNER: ON" if g.tuner_on else "TUNER: OFF")
            self.ref_pitch_spin.setValue(max(435, min(447, g.tuner_ref_pitch)))
        finally:
            self._updating = False

    def _populate_drum_styles(self) -> None:
        q = self.drum_search.text().strip().lower()
        self.drum_list.blockSignals(True)
        self.drum_list.clear()
        for style in self.catalog.drum_styles:
            label = f"{style.id + 1:03d}  {style.name}   ({style.default_bpm} BPM)"
            if q and q not in label.lower():
                continue
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, style.id)
            self.drum_list.addItem(item)
        self.drum_list.blockSignals(False)
        self._select_style_in_list(self._selected_style)

    def _select_style_in_list(self, style_id: int) -> None:
        self.drum_list.blockSignals(True)
        for i in range(self.drum_list.count()):
            item = self.drum_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == style_id:
                self.drum_list.setCurrentRow(i)
                self.drum_list.scrollToItem(item)
                break
        self.drum_list.blockSignals(False)

    def _on_drum_play(self, checked: bool) -> None:
        self.btn_drum_play.setText("■  STOP DRUMS" if checked else "▶  PLAY DRUMS")
        if not self._updating:
            self.drumPlayToggled.emit(checked)

    def _on_drum_style_selected(self, item: QListWidgetItem | None, _prev) -> None:
        if item is None or self._updating:
            return
        style_id = int(item.data(Qt.ItemDataRole.UserRole))
        self._selected_style = style_id
        self.drumStyleChanged.emit(style_id)

    def _on_looper_pre(self, checked: bool) -> None:
        self.btn_pre.setText("Position: PRE" if checked else "Position: POST")
        self.looperPrePostChanged.emit(checked)

    def _on_tuner_toggled(self, checked: bool) -> None:
        self.btn_tuner.setText("TUNER: ON" if checked else "TUNER: OFF")
        if not self._updating:
            self.tunerToggled.emit(checked)
