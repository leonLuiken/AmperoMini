"""Preset Browser sidebar: User (P01-1..P33-3) & Factory (F01-1..F33-3), search, backup/import/export."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...catalog.models import preset_code


class PresetBrowserPanel(QFrame):
    """Left sidebar listing User (99) and Factory (99) presets with filter & file actions."""

    presetSelected = Signal(int, int)   # (bank: 1=User/0=Factory, patch: 0..98)
    syncBankRequested = Signal(int)     # bank
    saveRequested = Signal()
    saveAsRequested = Signal()
    exportRequested = Signal()
    importRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumWidth(250)
        self.setMaximumWidth(320)

        self._active_bank: int = 1  # 1 = User, 0 = Factory
        self._names: dict[int, list[str]] = {
            1: [f"User {i + 1:02d}" for i in range(99)],
            0: [f"Factory {i + 1:02d}" for i in range(99)],
        }
        self._selected_bank: int = 1
        self._selected_patch: int = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        title_row = QHBoxLayout()
        title = QLabel("PRESETS")
        title.setStyleSheet("font-weight: 700; color: #f59e0b; letter-spacing: 1px;")
        self.btn_sync_bank = QPushButton("Sync Bank")
        self.btn_sync_bank.setToolTip("Read all 99 preset names in this bank from device")
        self.btn_sync_bank.clicked.connect(lambda: self.syncBankRequested.emit(self._active_bank))
        title_row.addWidget(title)
        title_row.addStretch()
        title_row.addWidget(self.btn_sync_bank)
        layout.addLayout(title_row)

        # User / Factory bank tabs
        bank_row = QHBoxLayout()
        bank_row.setSpacing(6)
        self.btn_user = QPushButton("User (P01–P33)")
        self.btn_user.setCheckable(True)
        self.btn_user.setChecked(True)
        self.btn_factory = QPushButton("Factory (F01–F33)")
        self.btn_factory.setCheckable(True)
        self.btn_user.clicked.connect(lambda: self._switch_bank(1))
        self.btn_factory.clicked.connect(lambda: self._switch_bank(0))
        bank_row.addWidget(self.btn_user)
        bank_row.addWidget(self.btn_factory)
        layout.addLayout(bank_row)

        # Search bar
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter presets (e.g. P01, Metal, Clean)...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._rebuild_list)
        layout.addWidget(self.search_edit)

        # Preset list
        self.list_widget = QListWidget()
        self.list_widget.setAlternatingRowColors(True)
        self.list_widget.itemActivated.connect(self._on_item_activated)
        self.list_widget.itemClicked.connect(self._on_item_activated)
        layout.addWidget(self.list_widget, stretch=1)

        # Action buttons
        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self.btn_save = QPushButton("Save")
        self.btn_save.setProperty("accent", True)
        self.btn_save.clicked.connect(self.saveRequested.emit)
        self.btn_save_as = QPushButton("Save As...")
        self.btn_save_as.clicked.connect(self.saveAsRequested.emit)
        row1.addWidget(self.btn_save)
        row1.addWidget(self.btn_save_as)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.btn_export = QPushButton("Export JSON")
        self.btn_export.clicked.connect(self.exportRequested.emit)
        self.btn_import = QPushButton("Import JSON")
        self.btn_import.clicked.connect(self.importRequested.emit)
        row2.addWidget(self.btn_export)
        row2.addWidget(self.btn_import)
        layout.addLayout(row2)

        self._rebuild_list()

    def set_preset_name(self, bank: int, patch: int, name: str) -> None:
        if bank in self._names and 0 <= patch < 99:
            self._names[bank][patch] = name or "(Empty)"
            if bank == self._active_bank:
                self._rebuild_list()

    def set_bank_names(self, bank: int, names: list[str]) -> None:
        if bank in self._names and len(names) == 99:
            self._names[bank] = [n or "(Empty)" for n in names]
            if bank == self._active_bank:
                self._rebuild_list()

    def highlight_preset(self, bank: int, patch: int) -> None:
        self._selected_bank = bank & 1
        self._selected_patch = max(0, min(98, patch))
        if self._active_bank != self._selected_bank:
            self._switch_bank(self._selected_bank)
        else:
            self._select_current_item()

    def _switch_bank(self, bank: int) -> None:
        self._active_bank = bank & 1
        self.btn_user.setChecked(self._active_bank == 1)
        self.btn_factory.setChecked(self._active_bank == 0)
        self._rebuild_list()

    def _rebuild_list(self) -> None:
        query = self.search_edit.text().strip().lower()
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        names = self._names[self._active_bank]
        for patch in range(99):
            code = preset_code(self._active_bank, patch)
            label = f"{code}   {names[patch]}"
            if query and query not in label.lower():
                continue
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, (self._active_bank, patch))
            self.list_widget.addItem(item)
        self.list_widget.blockSignals(False)
        self._select_current_item()

    def _select_current_item(self) -> None:
        if self._active_bank != self._selected_bank:
            return
        self.list_widget.blockSignals(True)
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            bank, patch = item.data(Qt.ItemDataRole.UserRole)
            if bank == self._selected_bank and patch == self._selected_patch:
                self.list_widget.setCurrentRow(i)
                self.list_widget.scrollToItem(item)
                break
        self.list_widget.blockSignals(False)

    def _on_item_activated(self, item: QListWidgetItem) -> None:
        bank, patch = item.data(Qt.ItemDataRole.UserRole)
        self._selected_bank = bank
        self._selected_patch = patch
        self.presetSelected.emit(bank, patch)
