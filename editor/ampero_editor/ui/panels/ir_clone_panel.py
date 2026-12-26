"""User IR (1–10, .wav -> 44.1 kHz Q23 1024-sample) & Sound Clone (1–10, .clo) management panel."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ...catalog.models import UserSlotInfo


class IrClonePanel(QWidget):
    """Manage the 10 User IR slots (.wav upload/rename/delete) and 10 Sound Clone slots (.clo)."""

    refreshIrsRequested = Signal()
    uploadIrRequested = Signal(int, str)   # (slot 0..9, wav_path)
    renameIrRequested = Signal(int, str)   # (slot 0..9, new_name)
    deleteIrRequested = Signal(int)

    refreshClonesRequested = Signal()
    uploadCloneRequested = Signal(int, str)  # (slot 0..9, clo_path)
    renameCloneRequested = Signal(int, str)
    deleteCloneRequested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ir_slots: list[UserSlotInfo] = [UserSlotInfo(i, "", True) for i in range(10)]
        self._clone_slots: list[UserSlotInfo] = [UserSlotInfo(i, "", True) for i in range(10)]

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # ---- Left: User IRs (1..10) ----
        ir_grp = QGroupBox("User Cabinet IRs (Slots 1–10 • 44.1 kHz / 1024-sample Q23)")
        ir_v = QVBoxLayout(ir_grp)
        ir_info = QLabel(
            "Supports mono/stereo WAV files (16/24/32-bit PCM or 32-bit float). "
            "Automatically resampled to 44.1 kHz & converted to 1024 Q23 samples."
        )
        ir_info.setWordWrap(True)
        ir_info.setStyleSheet("color: #94a3b8; font-size: 11px;")
        ir_v.addWidget(ir_info)

        self.ir_list = QListWidget()
        self.ir_list.setAlternatingRowColors(True)
        ir_v.addWidget(self.ir_list, stretch=1)

        ir_btns = QHBoxLayout()
        btn_ir_refresh = QPushButton("Refresh")
        btn_ir_refresh.clicked.connect(self.refreshIrsRequested.emit)
        btn_ir_upload = QPushButton("Import WAV...")
        btn_ir_upload.setProperty("accent", True)
        btn_ir_upload.clicked.connect(self._on_upload_ir)
        btn_ir_rename = QPushButton("Rename")
        btn_ir_rename.clicked.connect(self._on_rename_ir)
        btn_ir_del = QPushButton("Delete")
        btn_ir_del.setProperty("danger", True)
        btn_ir_del.clicked.connect(self._on_delete_ir)
        for b in (btn_ir_refresh, btn_ir_upload, btn_ir_rename, btn_ir_del):
            ir_btns.addWidget(b)
        ir_v.addLayout(ir_btns)

        self.ir_progress = QProgressBar()
        self.ir_progress.setVisible(False)
        ir_v.addWidget(self.ir_progress)
        splitter.addWidget(ir_grp)

        # ---- Right: Sound Clones (1..10) ----
        clone_grp = QGroupBox("Sound Clones (1–5: FX1/FX2 Pedals • 6–10: AMP Models)")
        cl_v = QVBoxLayout(clone_grp)
        cl_info = QLabel(
            "Uploads compiled Hotone/Valeton .clo (VTSI binary, max 8192 bytes) models "
            "into Sound Clone slots 1–5 (FX1/FX2) or 6–10 (AMP)."
        )
        cl_info.setWordWrap(True)
        cl_info.setStyleSheet("color: #94a3b8; font-size: 11px;")
        cl_v.addWidget(cl_info)

        self.clone_list = QListWidget()
        self.clone_list.setAlternatingRowColors(True)
        cl_v.addWidget(self.clone_list, stretch=1)

        cl_btns = QHBoxLayout()
        btn_cl_refresh = QPushButton("Refresh")
        btn_cl_refresh.clicked.connect(self.refreshClonesRequested.emit)
        btn_cl_upload = QPushButton("Import .clo...")
        btn_cl_upload.setProperty("accent", True)
        btn_cl_upload.clicked.connect(self._on_upload_clone)
        btn_cl_rename = QPushButton("Rename")
        btn_cl_rename.clicked.connect(self._on_rename_clone)
        btn_cl_del = QPushButton("Delete")
        btn_cl_del.setProperty("danger", True)
        btn_cl_del.clicked.connect(self._on_delete_clone)
        for b in (btn_cl_refresh, btn_cl_upload, btn_cl_rename, btn_cl_del):
            cl_btns.addWidget(b)
        cl_v.addLayout(cl_btns)

        self.clone_progress = QProgressBar()
        self.clone_progress.setVisible(False)
        cl_v.addWidget(self.clone_progress)
        splitter.addWidget(clone_grp)

        root.addWidget(splitter, stretch=1)
        self.set_ir_slots(self._ir_slots)
        self.set_clone_slots(self._clone_slots)

    def set_ir_slots(self, slots: list[UserSlotInfo]) -> None:
        self._ir_slots = list(slots)
        cur = self.ir_list.currentRow()
        self.ir_list.clear()
        for s in self._ir_slots:
            label = f"User IR {s.slot + 1:02d}   —   {'(Empty)' if s.empty else s.name}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, s.slot)
            self.ir_list.addItem(item)
        if 0 <= cur < self.ir_list.count():
            self.ir_list.setCurrentRow(cur)
        elif self.ir_list.count():
            self.ir_list.setCurrentRow(0)

    def set_clone_slots(self, slots: list[UserSlotInfo]) -> None:
        self._clone_slots = list(slots)
        cur = self.clone_list.currentRow()
        self.clone_list.clear()
        for s in self._clone_slots:
            kind = "FX1/FX2" if s.slot < 5 else "AMP"
            label = f"Clone {s.slot + 1:02d} [{kind}]   —   {'(Empty)' if s.empty else s.name}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, s.slot)
            self.clone_list.addItem(item)
        if 0 <= cur < self.clone_list.count():
            self.clone_list.setCurrentRow(cur)
        elif self.clone_list.count():
            self.clone_list.setCurrentRow(0)

    def set_ir_progress(self, cur: int, total: int) -> None:
        self.ir_progress.setVisible(cur < total)
        self.ir_progress.setMaximum(total)
        self.ir_progress.setValue(cur)

    def set_clone_progress(self, cur: int, total: int) -> None:
        self.clone_progress.setVisible(cur < total)
        self.clone_progress.setMaximum(total)
        self.clone_progress.setValue(cur)

    def _selected_ir_slot(self) -> int | None:
        item = self.ir_list.currentItem()
        return None if item is None else int(item.data(Qt.ItemDataRole.UserRole))

    def _selected_clone_slot(self) -> int | None:
        item = self.clone_list.currentItem()
        return None if item is None else int(item.data(Qt.ItemDataRole.UserRole))

    def _on_upload_ir(self) -> None:
        slot = self._selected_ir_slot()
        if slot is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Select Impulse Response WAV", "", "WAV Files (*.wav);;All Files (*)")
        if path:
            self.uploadIrRequested.emit(slot, path)

    def _on_rename_ir(self) -> None:
        slot = self._selected_ir_slot()
        if slot is None:
            return
        if slot == 9:
            QMessageBox.information(
                self,
                "Firmware Quirk (Slot 10)",
                "Note: Ampero Mini V2.2 firmware has a bounds-check bug (`slot < 9`) on IR_RENAME.\n"
                "Re-uploading the WAV with the desired filename works reliably for Slot 10.",
            )
        cur_name = self._ir_slots[slot].name
        name, ok = QInputDialog.getText(self, "Rename User IR", f"New name for User IR {slot + 1} (max 15 chars):", text=cur_name)
        if ok and name.strip():
            self.renameIrRequested.emit(slot, name.strip()[:15])

    def _on_delete_ir(self) -> None:
        slot = self._selected_ir_slot()
        if slot is None:
            return
        res = QMessageBox.question(self, "Delete User IR", f"Clear User IR slot {slot + 1} on device?")
        if res == QMessageBox.StandardButton.Yes:
            self.deleteIrRequested.emit(slot)

    def _on_upload_clone(self) -> None:
        slot = self._selected_clone_slot()
        if slot is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Select Sound Clone (.clo)", "", "Clone Files (*.clo *.bin);;All Files (*)")
        if path:
            self.uploadCloneRequested.emit(slot, path)

    def _on_rename_clone(self) -> None:
        slot = self._selected_clone_slot()
        if slot is None:
            return
        cur_name = self._clone_slots[slot].name
        name, ok = QInputDialog.getText(self, "Rename Sound Clone", f"New name for Clone {slot + 1} (max 15 chars):", text=cur_name)
        if ok and name.strip():
            self.renameCloneRequested.emit(slot, name.strip()[:15])

    def _on_delete_clone(self) -> None:
        slot = self._selected_clone_slot()
        if slot is None:
            return
        res = QMessageBox.question(self, "Delete Sound Clone", f"Clear Sound Clone slot {slot + 1} on device?")
        if res == QMessageBox.StandardButton.Yes:
            self.deleteCloneRequested.emit(slot)
