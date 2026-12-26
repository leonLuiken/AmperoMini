"""Main window orchestrating the Ampero Mini Editor UI, MIDI/Simulator client, and background transfers."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSlider,
    QSpinBox,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..catalog.models import FirmwareCatalog, GlobalSettings, Preset, preset_code
from ..protocol import codec
from ..protocol import constants as C
from ..protocol.client import AmperoClient, DeviceEvent
from ..protocol.simulator import AmperoMiniSimulator
from ..protocol.transport import RtMidiTransport, find_ampero_ports, list_midi_ports
from .panels.ctrl_exp_panel import CtrlExpPanel
from .panels.global_panel import GlobalSettingsPanel
from .panels.ir_clone_panel import IrClonePanel
from .panels.module_editor import ModuleEditorPanel
from .panels.preset_browser import PresetBrowserPanel
from .panels.tools_panel import ToolsPanel
from .widgets.signal_chain import SignalChainWidget

SIMULATOR_KEY = "__simulator__"


class _BulkUploadWorker(QThread):
    progress = Signal(int, int)
    succeeded = Signal()
    failed = Signal(str)

    def __init__(self, fn) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            self._fn(lambda cur, tot: self.progress.emit(cur, tot))
            self.succeeded.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class _BankSyncWorker(QThread):
    progress = Signal(int, int)
    finished_names = Signal(int, list)
    failed = Signal(str)

    def __init__(self, client: AmperoClient, bank: int) -> None:
        super().__init__()
        self._client = client
        self._bank = bank

    def run(self) -> None:
        names: list[str] = []
        try:
            for patch in range(99):
                if self.isInterruptionRequested():
                    return
                p = self._client.read_preset(self._bank, patch, timeout=2.0)
                names.append(p.name)
                self.progress.emit(patch + 1, 99)
            self.finished_names.emit(self._bank, names)
        except Exception as exc:
            self.failed.emit(str(exc))


class _SaveAsDialog(QDialog):
    def __init__(self, current_patch: int, current_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Save Preset to User Bank")
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.slot_combo = QComboBox()
        for idx in range(99):
            self.slot_combo.addItem(preset_code(1, idx), idx)
        self.slot_combo.setCurrentIndex(max(0, min(98, current_patch)))

        self.name_edit = QLineEdit(current_name)
        self.name_edit.setMaxLength(16)

        form.addRow("Target User Slot:", self.slot_combo)
        form.addRow("Preset Name:", self.name_edit)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def result_values(self) -> tuple[int, str]:
        return int(self.slot_combo.currentData()), self.name_edit.text().strip() or "Untitled"


class MainWindow(QMainWindow):
    """Linux-native Hotone Ampero Mini (V2.2) Editor."""

    deviceEventReceived = Signal(object)

    def __init__(
        self,
        catalog: FirmwareCatalog | None = None,
        auto_connect: bool = True,
        force_simulator: bool = False,
    ) -> None:
        super().__init__()
        self.catalog = catalog or FirmwareCatalog.load()
        self.client = AmperoClient(self.catalog)
        self.client.set_event_callback(lambda ev: self.deviceEventReceived.emit(ev))
        self.deviceEventReceived.connect(self._on_device_event)

        self._simulator = AmperoMiniSimulator(self.catalog)
        self._preset: Preset = Preset()
        self._globals: GlobalSettings = GlobalSettings()
        self._updating_topbar = False
        self._dirty = False
        self._workers: list[QThread] = []

        self.setWindowTitle("Ampero Mini Editor (Linux Native • Firmware V2.2)")
        self.resize(1380, 860)

        self._build_ui()
        self._refresh_midi_devices()

        if force_simulator:
            sim_idx = self.device_combo.findData(SIMULATOR_KEY)
            if sim_idx >= 0:
                self.device_combo.setCurrentIndex(sim_idx)

        if auto_connect:
            self._connect_selected_device()

    # ---- UI Construction ----

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_v = QVBoxLayout(central)
        main_v.setContentsMargins(8, 8, 8, 8)
        main_v.setSpacing(8)

        # ---- Top Bar ----
        topbar = QFrame()
        topbar.setObjectName("TopBar")
        tb = QHBoxLayout(topbar)
        tb.setContentsMargins(10, 8, 10, 8)
        tb.setSpacing(10)

        brand = QLabel("AMPERO MINI")
        brand.setStyleSheet("font-weight: 800; font-size: 15px; color: #f59e0b; letter-spacing: 1px;")
        tb.addWidget(brand)

        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(285)
        tb.addWidget(self.device_combo)

        btn_rescan = QPushButton("Scan MIDI")
        btn_rescan.clicked.connect(self._refresh_midi_devices)
        tb.addWidget(btn_rescan)

        self.btn_connect = QPushButton("Connect")
        self.btn_connect.setProperty("accent", True)
        self.btn_connect.clicked.connect(self._toggle_connection)
        tb.addWidget(self.btn_connect)

        self.status_badge = QLabel("Disconnected")
        self.status_badge.setStyleSheet(
            "padding: 4px 10px; border-radius: 10px; background: #262b36; color: #94a3b8; font-weight: 600;"
        )
        tb.addWidget(self.status_badge)

        tb.addSpacing(12)

        # Active preset controls
        self.patch_code_lbl = QLabel("P01-1")
        self.patch_code_lbl.setStyleSheet(
            "font-family: monospace; font-size: 14px; font-weight: 800; color: #38bdf8; "
            "background: #111318; border: 1px solid #323846; border-radius: 5px; padding: 4px 8px;"
        )
        tb.addWidget(self.patch_code_lbl)

        self.patch_name_edit = QLineEdit()
        self.patch_name_edit.setMaxLength(16)
        self.patch_name_edit.setMinimumWidth(160)
        self.patch_name_edit.setMaximumWidth(200)
        self.patch_name_edit.setPlaceholderText("Preset Name")
        self.patch_name_edit.editingFinished.connect(self._on_patch_name_edited)
        tb.addWidget(self.patch_name_edit)

        tb.addWidget(QLabel("Vol:"))
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 99)
        self.vol_slider.setFixedWidth(90)
        self.vol_slider.valueChanged.connect(self._on_volume_changed)
        self.vol_val_lbl = QLabel("50")
        self.vol_val_lbl.setFixedWidth(24)
        tb.addWidget(self.vol_slider)
        tb.addWidget(self.vol_val_lbl)

        tb.addWidget(QLabel("BPM:"))
        self.tempo_spin = QSpinBox()
        self.tempo_spin.setRange(40, 250)
        self.tempo_spin.setValue(120)
        self.tempo_spin.valueChanged.connect(self._on_tempo_changed)
        tb.addWidget(self.tempo_spin)

        btn_tap = QPushButton("TAP")
        btn_tap.setFixedWidth(48)
        btn_tap.clicked.connect(self._on_tap_tempo)
        tb.addWidget(btn_tap)

        btn_reload = QPushButton("Reload")
        btn_reload.setToolTip("Reload current active preset from device")
        btn_reload.clicked.connect(self._reload_current_preset)
        tb.addWidget(btn_reload)

        tb.addStretch()
        main_v.addWidget(topbar)

        # ---- Signal Chain Strip ----
        self.signal_chain = SignalChainWidget(self.catalog)
        self.signal_chain.moduleSelected.connect(self._on_module_selected)
        self.signal_chain.moduleToggled.connect(self._on_module_toggled)
        self.signal_chain.chainReordered.connect(self._on_chain_reordered)
        main_v.addWidget(self.signal_chain)

        # ---- Main Splitter: Left Preset Browser | Right Tabs ----
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.preset_browser = PresetBrowserPanel()
        self.preset_browser.presetSelected.connect(self._on_preset_selected)
        self.preset_browser.syncBankRequested.connect(self._on_sync_bank)
        self.preset_browser.saveRequested.connect(self._on_save_preset)
        self.preset_browser.saveAsRequested.connect(self._on_save_as_preset)
        self.preset_browser.exportRequested.connect(self._on_export_preset)
        self.preset_browser.importRequested.connect(self._on_import_preset)
        splitter.addWidget(self.preset_browser)

        self.tabs = QTabWidget()

        # Tab 1: Tone Editor
        self.module_editor = ModuleEditorPanel(self.catalog)
        self.module_editor.moduleToggled.connect(self._on_module_toggled)
        self.module_editor.effectChanged.connect(self._on_effect_changed)
        self.module_editor.paramChanged.connect(self._on_param_changed)
        self.module_editor.resetDefaultsRequested.connect(self._on_reset_module_defaults)
        self.tabs.addTab(self.module_editor, "Tone Editor")

        # Tab 2: CTRL & EXP
        self.ctrl_exp_panel = CtrlExpPanel(self.catalog)
        self.ctrl_exp_panel.ctrlAssignChanged.connect(self._on_ctrl_assign)
        self.ctrl_exp_panel.ctrlFunChanged.connect(self._on_ctrl_fun)
        self.ctrl_exp_panel.ctrlLedChanged.connect(self._on_ctrl_led)
        self.ctrl_exp_panel.ctrlTriggered.connect(self._on_ctrl_trigger)
        self.ctrl_exp_panel.volPositionChanged.connect(self._on_vol_position)
        self.ctrl_exp_panel.expModeChanged.connect(self._on_exp_mode)
        self.ctrl_exp_panel.expTargetChanged.connect(self._on_exp_target)
        self.ctrl_exp_panel.expRangeChanged.connect(self._on_exp_range)
        self.ctrl_exp_panel.exp1VolRangeChanged.connect(self._on_exp1_vol_range)
        self.ctrl_exp_panel.knobChanged.connect(self._on_knob_changed)
        self.tabs.addTab(self.ctrl_exp_panel, "CTRL && EXP")

        # Tab 3: Global Settings & Global EQ
        self.global_panel = GlobalSettingsPanel()
        self.global_panel.globalByteChanged.connect(self._on_global_byte)
        self.global_panel.nocabChanged.connect(self._on_nocab_changed)
        self.global_panel.globalEqOnChanged.connect(self._on_global_eq_on)
        self.global_panel.globalEqParamChanged.connect(self._on_global_eq_param)
        self.global_panel.refreshRequested.connect(self._refresh_globals)
        self.tabs.addTab(self.global_panel, "Global && EQ")

        # Tab 4: User IR & Sound Clone
        self.ir_clone_panel = IrClonePanel()
        self.ir_clone_panel.refreshIrsRequested.connect(self._refresh_user_irs)
        self.ir_clone_panel.uploadIrRequested.connect(self._on_upload_ir)
        self.ir_clone_panel.renameIrRequested.connect(self._on_rename_ir)
        self.ir_clone_panel.deleteIrRequested.connect(self._on_delete_ir)
        self.ir_clone_panel.refreshClonesRequested.connect(self._refresh_user_clones)
        self.ir_clone_panel.uploadCloneRequested.connect(self._on_upload_clone)
        self.ir_clone_panel.renameCloneRequested.connect(self._on_rename_clone)
        self.ir_clone_panel.deleteCloneRequested.connect(self._on_delete_clone)
        self.tabs.addTab(self.ir_clone_panel, "User IR && Clones")

        # Tab 5: Drum, Looper & Tuner
        self.tools_panel = ToolsPanel(self.catalog)
        self.tools_panel.drumScreenToggled.connect(lambda on: self._safe_call(self.client.set_drum_screen, on))
        self.tools_panel.drumPlayToggled.connect(lambda on: self._safe_call(self.client.set_drum_play, on))
        self.tools_panel.drumStyleChanged.connect(lambda s: self._safe_call(self.client.set_drum_style, s))
        self.tools_panel.drumVolumeChanged.connect(lambda v: self._safe_call(self.client.set_drum_volume, v))
        self.tools_panel.drumTempoChanged.connect(lambda bpm: self._safe_call(self.client.set_drum_tempo, bpm))
        self.tools_panel.drumLooperSyncToggled.connect(
            lambda on: self._safe_call(self.client.set_global_byte, C.ADDR_GLOBAL_DRUM_LOOPER_SYNC, 1 if on else 0)
        )
        self.tools_panel.bpmSyncToggled.connect(
            lambda on: self._safe_call(self.client.set_global_byte, C.ADDR_GLOBAL_BPM_SYNC, 1 if on else 0)
        )
        self.tools_panel.looperScreenToggled.connect(lambda on: self._safe_call(self.client.set_looper_screen, on))
        self.tools_panel.looperRecOverdub.connect(lambda: self._safe_call(self.client.looper_rec_overdub))
        self.tools_panel.looperPlayStop.connect(lambda play: self._safe_call(self.client.looper_play_stop, play))
        self.tools_panel.looperHalfSpeed.connect(lambda h: self._safe_call(self.client.looper_half_speed, h))
        self.tools_panel.looperReverse.connect(lambda r: self._safe_call(self.client.looper_reverse, r))
        self.tools_panel.looperClear.connect(lambda: self._safe_call(self.client.looper_clear))
        self.tools_panel.looperRecLevelChanged.connect(lambda v: self._safe_call(self.client.looper_rec_level, v))
        self.tools_panel.looperLoopLevelChanged.connect(lambda v: self._safe_call(self.client.looper_loop_level, v))
        self.tools_panel.looperPrePostChanged.connect(lambda pre: self._safe_call(self.client.looper_pre_post, pre))
        self.tools_panel.tunerToggled.connect(lambda on: self._safe_call(self.client.set_tuner_on, on))
        self.tools_panel.tunerRefPitchChanged.connect(lambda hz: self._safe_call(self.client.set_tuner_ref_pitch, hz))
        self.tabs.addTab(self.tools_panel, "Drum / Looper / Tuner")

        splitter.addWidget(self.tabs)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        main_v.addWidget(splitter, stretch=1)

        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage("Ready — select Ampero Mini USB-MIDI or Built-in Simulator")

    # ---- Connection Management ----

    def _refresh_midi_devices(self) -> None:
        self.device_combo.clear()
        in_match, out_match = find_ampero_ports()
        in_ports, out_ports = list_midi_ports()

        if in_match and out_match:
            self.device_combo.addItem(f"USB-MIDI: {out_match} (Auto-Detected)", (in_match, out_match))

        self.device_combo.addItem("Built-in Ampero Mini Simulator (V2.2)", SIMULATOR_KEY)

        for out_p in out_ports:
            if out_p == out_match:
                continue
            # Pair with matching input port if available
            in_p = out_p if out_p in in_ports else (in_ports[0] if in_ports else None)
            if in_p:
                self.device_combo.addItem(f"MIDI Port: {out_p}", (in_p, out_p))

    def _toggle_connection(self) -> None:
        if self.client.connected:
            self.client.disconnect()
            self._update_connection_badge(False)
            self.statusBar().showMessage("Disconnected")
        else:
            self._connect_selected_device()

    def _connect_selected_device(self) -> None:
        data = self.device_combo.currentData()
        try:
            if data == SIMULATOR_KEY or data is None:
                transport = self._simulator
            else:
                in_p, out_p = data
                transport = RtMidiTransport(in_p, out_p)

            self.client.attach_transport(transport)
            mtype, bank, patch = self.client.connect(timeout=2.5)
            self._globals = self.client.fetch_globals(timeout=2.5)
            self._preset = self.client.read_running_preset(timeout=3.0)
            self._preset.bank = bank
            self._preset.patch = patch

            # Populate simulator preset names instantly if using simulator
            if transport is self._simulator:
                self.preset_browser.set_bank_names(1, [p.name for p in self._simulator.user_presets])
                self.preset_browser.set_bank_names(0, [p.name for p in self._simulator.factory_presets])
            else:
                self.preset_browser.set_preset_name(bank, patch, self._preset.name)

            self._refresh_user_irs()
            self._refresh_user_clones()

            self._update_connection_badge(True, f"{transport.name} • {self._globals.firmware_version}")
            self._sync_ui_from_state()
            self.statusBar().showMessage(
                f"Connected to {transport.name} (MachineType={mtype}, {self._globals.firmware_version})"
            )
        except Exception as exc:
            self.client.disconnect()
            self._update_connection_badge(False)
            QMessageBox.critical(self, "Connection Error", f"Could not connect to Ampero Mini:\n{exc}")

    def _update_connection_badge(self, connected: bool, label: str = "") -> None:
        if connected:
            self.btn_connect.setText("Disconnect")
            self.status_badge.setText("Connected")
            self.status_badge.setToolTip(label)
            self.status_badge.setStyleSheet(
                "padding: 4px 10px; border-radius: 10px; background: #14532d; color: #86efac; font-weight: 700;"
            )
        else:
            self.btn_connect.setText("Connect")
            self.status_badge.setText("Disconnected")
            self.status_badge.setStyleSheet(
                "padding: 4px 10px; border-radius: 10px; background: #262b36; color: #94a3b8; font-weight: 600;"
            )

    def _safe_call(self, fn, *args, **kwargs) -> bool:
        if not self.client.connected:
            self.statusBar().showMessage("Not connected — connect to device or simulator first")
            return False
        try:
            fn(*args, **kwargs)
            return True
        except Exception as exc:
            self.statusBar().showMessage(f"MIDI error: {exc}")
            return False

    # ---- UI State Sync ----

    def _sync_ui_from_state(self) -> None:
        self._updating_topbar = True
        try:
            mark = " *" if self._dirty else ""
            self.patch_code_lbl.setText(f"{self._preset.code}{mark}")
            self.patch_name_edit.setText(self._preset.name)
            self.vol_slider.setValue(self._preset.volume)
            self.vol_val_lbl.setText(str(self._preset.volume))
            self.tempo_spin.setValue(self._preset.tempo)
        finally:
            self._updating_topbar = False

        self.preset_browser.highlight_preset(self._preset.bank, self._preset.patch)
        self.signal_chain.update_from_preset(self._preset)
        self.module_editor.set_context(self._preset, self.signal_chain.selected_module)
        self.ctrl_exp_panel.update_from_preset(self._preset)
        self.global_panel.update_from_globals(self._globals)
        self.tools_panel.update_from_globals(self._globals)

    def _mark_dirty(self) -> None:
        self._dirty = True
        self.patch_code_lbl.setText(f"{self._preset.code} *")

    # ---- Topbar & Signal Chain Slots ----

    def _on_patch_name_edited(self) -> None:
        if self._updating_topbar:
            return
        name = self.patch_name_edit.text().strip()[:16]
        if name and name != self._preset.name:
            self._preset.name = name
            self._mark_dirty()

    def _on_volume_changed(self, val: int) -> None:
        self.vol_val_lbl.setText(str(val))
        if self._updating_topbar:
            return
        self._preset.volume = val
        self._mark_dirty()
        self._safe_call(self.client.set_patch_volume, val)

    def _on_tempo_changed(self, bpm: int) -> None:
        if self._updating_topbar:
            return
        self._preset.tempo = bpm
        self._mark_dirty()
        self._safe_call(self.client.set_patch_tempo, bpm)

    def _on_tap_tempo(self) -> None:
        if self._safe_call(self.client.tap_tempo):
            if self.client.transport is self._simulator:
                self._preset.tempo = self._simulator.running_preset.tempo
                self._updating_topbar = True
                self.tempo_spin.setValue(self._preset.tempo)
                self._updating_topbar = False

    def _on_module_selected(self, module_id: int) -> None:
        self.module_editor.set_context(self._preset, module_id)
        self.tabs.setCurrentWidget(self.module_editor)

    def _on_module_toggled(self, module_id: int, enabled: bool) -> None:
        self._preset.modules[module_id].enabled = enabled
        self._mark_dirty()
        self.signal_chain.update_from_preset(self._preset)
        if module_id == self.signal_chain.selected_module:
            self.module_editor.refresh_values()
        self._safe_call(self.client.set_module_enabled, module_id, enabled)

    def _on_chain_reordered(self, sequence: list[int]) -> None:
        self._preset.signal_chain = list(sequence)
        self._mark_dirty()
        self._safe_call(self.client.set_signal_chain, sequence)

    def _on_effect_changed(self, module_id: int, pc_encode: int) -> None:
        eff = self.catalog.get_effect_by_pc(module_id, pc_encode)
        self._preset.modules[module_id].pc_encode = eff.pc_encode
        self._preset.modules[module_id].params = eff.default_params()
        self._mark_dirty()
        self.signal_chain.update_from_preset(self._preset)
        self.module_editor.refresh_values()
        self.ctrl_exp_panel.update_from_preset(self._preset)
        self._safe_call(self.client.set_module_effect, module_id, eff.pc_encode)

    def _on_param_changed(self, module_id: int, pc_encode: int, param_idx: int, mcu_val: int) -> None:
        mstate = self._preset.modules[module_id]
        eff = self.catalog.get_effect_by_pc(module_id, pc_encode)
        mstate.params[param_idx] = mcu_val
        self._mark_dirty()

        pspec = eff.params[param_idx]
        synced = eff.is_param_synced(param_idx, mstate.params)
        self._safe_call(
            self.client.set_module_param,
            module_id,
            pc_encode,
            param_idx,
            mcu_val,
            synced=synced,
            sync_wire_max=pspec.sync_wire_max,
        )

        # If a Sync toggle was flipped, match firmware behavior: reset target param to default / 1/4 (4)
        if pspec.is_sync_toggle and pspec.sync_target is not None:
            t_idx = pspec.sync_target
            t_spec = eff.params[t_idx]
            new_target = 4 if mcu_val != 0 else t_spec.default
            mstate.params[t_idx] = new_target
            self._safe_call(
                self.client.set_module_param,
                module_id,
                pc_encode,
                t_idx,
                new_target,
                synced=(mcu_val != 0),
                sync_wire_max=t_spec.sync_wire_max,
            )

    def _on_reset_module_defaults(self, module_id: int) -> None:
        mstate = self._preset.modules[module_id]
        eff = self.catalog.get_effect_by_pc(module_id, mstate.pc_encode)
        mstate.params = eff.default_params()
        self._mark_dirty()
        self.module_editor.refresh_values()
        # Re-selecting effect on device resets all parameters to firmware defaults
        self._safe_call(self.client.set_module_effect, module_id, eff.pc_encode)

    # ---- Preset Browser Operations ----

    def _on_preset_selected(self, bank: int, patch: int) -> None:
        if not self.client.connected:
            return
        try:
            self.client.select_preset(bank, patch)
            self._preset = self.client.read_running_preset(timeout=3.0)
            self._preset.bank = bank
            self._preset.patch = patch
            self._dirty = False
            self.preset_browser.set_preset_name(bank, patch, self._preset.name)
            self._sync_ui_from_state()
            self.statusBar().showMessage(f"Loaded {self._preset.code} — {self._preset.name}")
        except Exception as exc:
            self.statusBar().showMessage(f"Failed to load preset: {exc}")

    def _reload_current_preset(self) -> None:
        if not self.client.connected:
            return
        try:
            bank, patch = self._preset.bank, self._preset.patch
            self._preset = self.client.read_running_preset(timeout=3.0)
            self._preset.bank = bank
            self._preset.patch = patch
            self._dirty = False
            self._sync_ui_from_state()
            self.statusBar().showMessage("Reloaded live preset from device")
        except Exception as exc:
            QMessageBox.warning(self, "Reload Error", str(exc))

    def _on_save_preset(self) -> None:
        if not self.client.connected:
            return
        if self._preset.bank == 0:
            # Factory presets are read-only; redirect to Save As User slot
            self._on_save_as_preset()
            return
        try:
            self._preset.name = self.patch_name_edit.text().strip()[:16] or self._preset.name
            self.client.write_preset(self._preset, target_patch=self._preset.patch)
            self._dirty = False
            self.preset_browser.set_preset_name(1, self._preset.patch, self._preset.name)
            self._sync_ui_from_state()
            self.statusBar().showMessage(f"Saved {self._preset.code} ({self._preset.name}) to device")
        except Exception as exc:
            QMessageBox.critical(self, "Save Failed", str(exc))

    def _on_save_as_preset(self) -> None:
        if not self.client.connected:
            return
        dlg = _SaveAsDialog(self._preset.patch, self.patch_name_edit.text().strip() or self._preset.name, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        target_patch, new_name = dlg.result_values()
        try:
            self._preset.bank = 1
            self._preset.patch = target_patch
            self._preset.name = new_name
            self.client.write_preset(self._preset, target_patch=target_patch)
            self._dirty = False
            self.preset_browser.set_preset_name(1, target_patch, new_name)
            self._sync_ui_from_state()
            self.statusBar().showMessage(f"Saved preset to {self._preset.code} ({new_name})")
        except Exception as exc:
            QMessageBox.critical(self, "Save As Failed", str(exc))

    def _on_export_preset(self) -> None:
        default_fn = f"{self._preset.code}_{self._preset.name.replace(' ', '_')}.json"
        path, _ = QFileDialog.getSaveFileName(self, "Export Preset JSON", default_fn, "Ampero Preset JSON (*.json)")
        if not path:
            return
        Path(path).write_text(json.dumps(self._preset.to_dict(), indent=2), encoding="utf-8")
        self.statusBar().showMessage(f"Exported preset to {path}")

    def _on_import_preset(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Preset JSON", "", "Ampero Preset JSON (*.json);;All Files (*)")
        if not path:
            return
        try:
            imported = Preset.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
            target_patch = self._preset.patch if self._preset.bank == 1 else 0
            imported.bank = 1
            imported.patch = target_patch
            self._preset = imported
            if self.client.connected:
                self.client.write_preset(self._preset, target_patch=target_patch)
                self.preset_browser.set_preset_name(1, target_patch, self._preset.name)
                self._dirty = False
            else:
                self._dirty = True
            self._sync_ui_from_state()
            self.statusBar().showMessage(f"Imported '{imported.name}' into {self._preset.code}")
        except Exception as exc:
            QMessageBox.critical(self, "Import Failed", str(exc))

    def _on_sync_bank(self, bank: int) -> None:
        if not self.client.connected:
            return
        label = "User" if bank == 1 else "Factory"
        dlg = QProgressDialog(f"Syncing 99 {label} presets from device...", "Cancel", 0, 99, self)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)

        worker = _BankSyncWorker(self.client, bank)
        self._workers.append(worker)
        worker.progress.connect(lambda c, t: dlg.setValue(c))
        dlg.canceled.connect(worker.requestInterruption)

        def on_done(b: int, names: list[str]) -> None:
            dlg.close()
            self.preset_browser.set_bank_names(b, names)
            self.statusBar().showMessage(f"Synced 99 {label} preset names from device")
            self._cleanup_worker(worker)

        def on_err(msg: str) -> None:
            dlg.close()
            QMessageBox.warning(self, "Bank Sync Error", msg)
            self._cleanup_worker(worker)

        worker.finished_names.connect(on_done)
        worker.failed.connect(on_err)
        worker.start()

    # ---- CTRL / EXP / Knobs Handlers ----

    def _on_ctrl_assign(self, mod_id: int, mask: int) -> None:
        self._preset.ctrl_assign[mod_id] = mask
        self._mark_dirty()
        self._safe_call(self.client.set_ctrl_assign, mod_id, mask)

    def _on_ctrl_fun(self, func: int) -> None:
        self._preset.ctrl_fun = func
        self._mark_dirty()
        self._safe_call(self.client.set_ctrl_function, func)

    def _on_ctrl_led(self, on: bool) -> None:
        self._preset.ctrl_led = 1 if on else 0
        self._mark_dirty()
        self._safe_call(self.client.set_ctrl_led, on)

    def _on_ctrl_trigger(self, num: int) -> None:
        if self._safe_call(self.client.trigger_ctrl_switch, num):
            if self.client.transport is self._simulator:
                self._preset = self._simulator.running_preset.clone()
                self.signal_chain.update_from_preset(self._preset)
                self.module_editor.refresh_values()

    def _on_vol_position(self, post: bool) -> None:
        self._preset.vol_position = 1 if post else 0
        self._mark_dirty()
        self._safe_call(self.client.set_vol_position, post)

    def _on_exp_mode(self, exp_idx: int, mode: int) -> None:
        self._preset.exp_targets[exp_idx] = mode
        self._mark_dirty()
        self._safe_call(self.client.set_exp_mode, exp_idx, mode)

    def _on_exp_target(self, exp_idx: int, target_idx: int, mod_pc: int, eff_pc: int, param_idx: int) -> None:
        slot = self._preset.exp_slots[exp_idx * 4 + target_idx]
        slot.module_pc = mod_pc
        slot.effect_pc = eff_pc
        slot.param_idx = param_idx
        self._mark_dirty()
        self._safe_call(self.client.set_exp_target, exp_idx, target_idx, mod_pc, eff_pc, param_idx)

    def _on_exp_range(self, exp_idx: int, target_idx: int, min_v: int, max_v: int, curve: int) -> None:
        slot = self._preset.exp_slots[exp_idx * 4 + target_idx]
        slot.min_val, slot.max_val, slot.curve = min_v, max_v, curve
        self._mark_dirty()
        self._safe_call(self.client.set_exp_range, exp_idx, target_idx, min_v, max_v, curve)

    def _on_exp1_vol_range(self, min_v: int, max_v: int, curve: int) -> None:
        self._preset.exp1_vol_min = min_v
        self._preset.exp1_vol_max = max_v
        self._preset.exp1_vol_curve = curve
        self._mark_dirty()
        self._safe_call(self.client.set_exp1_vol_range, min_v, max_v, curve)

    def _on_knob_changed(self, knob_idx: int, mod_pc: int, eff_pc: int, param_idx: int) -> None:
        k = self._preset.knobs[knob_idx]
        k.module_pc, k.effect_pc, k.param_idx = mod_pc, eff_pc, param_idx
        self._mark_dirty()
        self._safe_call(self.client.set_quick_knob, knob_idx, mod_pc, eff_pc, param_idx)

    # ---- Global Settings Handlers ----

    def _refresh_globals(self) -> None:
        if not self.client.connected:
            return
        try:
            self._globals = self.client.fetch_globals(timeout=2.5)
            self.global_panel.update_from_globals(self._globals)
            self.tools_panel.update_from_globals(self._globals)
            self.statusBar().showMessage("Reloaded global settings from device")
        except Exception as exc:
            QMessageBox.warning(self, "Global Read Error", str(exc))

    def _on_global_byte(self, addr: int, val: int) -> None:
        self._safe_call(self.client.set_global_byte, addr, val)

    def _on_nocab_changed(self, nocab_l: bool, nocab_r: bool) -> None:
        self._globals.nocab_l = nocab_l
        self._globals.nocab_r = nocab_r
        self._safe_call(self.client.set_nocab_isolate, nocab_l, nocab_r)

    def _on_global_eq_on(self, on: bool) -> None:
        self._globals.global_eq_on = on
        self._safe_call(self.client.set_global_eq_on, on)

    def _on_global_eq_param(self, idx: int, val: int) -> None:
        self._globals.global_eq_params[idx] = val
        self._safe_call(self.client.set_global_eq_param, idx, val)

    # ---- User IR & Clone Handlers ----

    def _refresh_user_irs(self) -> None:
        if not self.client.connected:
            return
        try:
            slots = self.client.query_all_user_irs(timeout=2.0)
            self.ir_clone_panel.set_ir_slots(slots)
            self.signal_chain.update_from_preset(self._preset)
            if self.signal_chain.selected_module == 4:
                self.module_editor.set_context(self._preset, 4)
        except Exception as exc:
            self.statusBar().showMessage(f"IR query error: {exc}")

    def _on_upload_ir(self, slot: int, wav_path: str) -> None:
        if not self.client.connected:
            return
        try:
            raw_wav = Path(wav_path).read_bytes()
            samples_q23 = codec.wav_bytes_to_ir_samples(raw_wav)
            ir_name = Path(wav_path).stem[:15]
        except Exception as exc:
            QMessageBox.critical(self, "Invalid WAV File", str(exc))
            return

        worker = _BulkUploadWorker(
            lambda cb: self.client.upload_user_ir(slot, ir_name, samples_q23, progress_cb=cb)
        )
        self._workers.append(worker)
        worker.progress.connect(self.ir_clone_panel.set_ir_progress)

        def on_ok() -> None:
            self.ir_clone_panel.set_ir_progress(1, 1)
            self._refresh_user_irs()
            self.statusBar().showMessage(f"Uploaded '{ir_name}' to User IR {slot + 1}")
            self._cleanup_worker(worker)

        def on_err(msg: str) -> None:
            self.ir_clone_panel.set_ir_progress(1, 1)
            QMessageBox.critical(self, "IR Upload Failed", msg)
            self._cleanup_worker(worker)

        worker.succeeded.connect(on_ok)
        worker.failed.connect(on_err)
        worker.start()

    def _on_rename_ir(self, slot: int, new_name: str) -> None:
        if self._safe_call(self.client.rename_user_ir, slot, new_name):
            self._refresh_user_irs()

    def _on_delete_ir(self, slot: int) -> None:
        if self._safe_call(self.client.delete_user_ir, slot):
            self._refresh_user_irs()

    def _refresh_user_clones(self) -> None:
        if not self.client.connected:
            return
        try:
            slots = self.client.query_all_user_clones(timeout=2.0)
            self.ir_clone_panel.set_clone_slots(slots)
            self.signal_chain.update_from_preset(self._preset)
            if self.signal_chain.selected_module in (0, 1, 2):
                self.module_editor.set_context(self._preset, self.signal_chain.selected_module)
        except Exception as exc:
            self.statusBar().showMessage(f"Clone query error: {exc}")

    def _on_upload_clone(self, slot: int, clo_path: str) -> None:
        if not self.client.connected:
            return
        try:
            clo_bytes = Path(clo_path).read_bytes()
            if len(clo_bytes) > 8192:
                raise ValueError(f"File is {len(clo_bytes)} bytes (max 8192 bytes for .clo VTSI model)")
            if not clo_bytes.startswith(b"VTSI"):
                res = QMessageBox.question(
                    self,
                    "Non-VTSI Header",
                    "This file does not start with the 'VTSI' magic header expected by Ampero Mini DSP.\n"
                    "Upload anyway?",
                )
                if res != QMessageBox.StandardButton.Yes:
                    return
            name = Path(clo_path).stem[:15]
        except Exception as exc:
            QMessageBox.critical(self, "Invalid Clone File", str(exc))
            return

        worker = _BulkUploadWorker(
            lambda cb: self.client.upload_user_clone(slot, name, clo_bytes, progress_cb=cb)
        )
        self._workers.append(worker)
        worker.progress.connect(self.ir_clone_panel.set_clone_progress)

        def on_ok() -> None:
            self.ir_clone_panel.set_clone_progress(1, 1)
            self._refresh_user_clones()
            self.statusBar().showMessage(f"Uploaded '{name}' to Sound Clone {slot + 1}")
            self._cleanup_worker(worker)

        def on_err(msg: str) -> None:
            self.ir_clone_panel.set_clone_progress(1, 1)
            QMessageBox.critical(self, "Clone Upload Failed", msg)
            self._cleanup_worker(worker)

        worker.succeeded.connect(on_ok)
        worker.failed.connect(on_err)
        worker.start()

    def _on_rename_clone(self, slot: int, new_name: str) -> None:
        if self._safe_call(self.client.rename_user_clone, slot, new_name):
            self._refresh_user_clones()

    def _on_delete_clone(self, slot: int) -> None:
        if self._safe_call(self.client.delete_user_clone, slot):
            self._refresh_user_clones()

    # ---- Hardware -> PC Event Bridge ----

    def _on_device_event(self, ev: DeviceEvent) -> None:
        k, d = ev.kind, ev.data
        if k == "patch_changed":
            self._on_preset_selected(d["bank"], d["patch"])
        elif k == "volume_changed":
            self._preset.volume = d["volume"]
            self._updating_topbar = True
            self.vol_slider.setValue(d["volume"])
            self.vol_val_lbl.setText(str(d["volume"]))
            self._updating_topbar = False
        elif k == "tempo_changed":
            self._preset.tempo = d["tempo"]
            self._updating_topbar = True
            self.tempo_spin.setValue(d["tempo"])
            self._updating_topbar = False
        elif k == "signal_chain_changed":
            self._preset.signal_chain = d["sequence"]
            self.signal_chain.update_from_preset(self._preset)
        elif k == "module_onoff":
            self._preset.modules[d["module"]].enabled = d["enabled"]
            self.signal_chain.update_from_preset(self._preset)
            if d["module"] == self.signal_chain.selected_module:
                self.module_editor.refresh_values()
        elif k == "module_effect":
            m = d["module"]
            eff = self.catalog.get_effect_by_pc(m, d["pc_encode"])
            self._preset.modules[m].pc_encode = eff.pc_encode
            self.signal_chain.update_from_preset(self._preset)
            if m == self.signal_chain.selected_module:
                self.module_editor.set_context(self._preset, m)
        elif k == "module_param":
            m, p_idx, wire = d["module"], d["param_idx"], d["wire_val"]
            mstate = self._preset.modules[m]
            eff = self.catalog.get_effect_by_pc(m, d["pc_encode"])
            if 0 <= p_idx < len(eff.params):
                pspec = eff.params[p_idx]
                if eff.is_param_synced(p_idx, mstate.params) and pspec.sync_wire_max:
                    mstate.params[p_idx] = codec.wire_param_to_mcu(wire, pspec.sync_wire_max)
                else:
                    mstate.params[p_idx] = wire
                if m == self.signal_chain.selected_module:
                    self.module_editor.refresh_values()
        elif k == "global_eq_on":
            self._globals.global_eq_on = d["enabled"]
            self.global_panel.update_from_globals(self._globals)
        elif k == "global_eq_param":
            self._globals.global_eq_params[d["index"]] = d["value"]
            self.global_panel.update_from_globals(self._globals)
        elif k == "drum_play":
            self._globals.drum_playing = d["playing"]
            self.tools_panel.update_from_globals(self._globals)
        elif k == "drum_style":
            self._globals.drum_style = d["style"]
            self.tools_panel.update_from_globals(self._globals)
        elif k == "drum_volume":
            self._globals.drum_volume = d["volume"]
            self.tools_panel.update_from_globals(self._globals)
        elif k == "drum_tempo":
            self._globals.drum_tempo = d["tempo"]
            self.tools_panel.update_from_globals(self._globals)
        elif k == "tuner_on":
            self._globals.tuner_on = d["enabled"]
            self.tools_panel.update_from_globals(self._globals)
        elif k == "tuner_ref_pitch":
            self._globals.tuner_ref_pitch = d["hz"]
            self.tools_panel.update_from_globals(self._globals)

    def _cleanup_worker(self, worker: QThread) -> None:
        if worker in self._workers:
            self._workers.remove(worker)
        worker.deleteLater()

    def closeEvent(self, event) -> None:
        for w in list(self._workers):
            w.requestInterruption()
            w.wait(500)
        self.client.disconnect()
        super().closeEvent(event)
