"""Dark pro-audio Qt6 stylesheet and Hotone Ampero Mini module color palette."""

from __future__ import annotations

# Distinct hardware-inspired accent colors for each of the 9 signal-chain modules
MODULE_COLORS: dict[int, str] = {
    0: "#22d3ee",  # FX1 - Cyan
    1: "#f59e0b",  # FX2 - Amber / Drive
    2: "#ef4444",  # AMP - Crimson Red
    3: "#14b8a6",  # NR  - Teal
    4: "#eab308",  # CAB - Gold
    5: "#22c55e",  # EQ  - Emerald
    6: "#a855f7",  # FX3 - Purple / Mod
    7: "#3b82f6",  # DLY - Sky Blue
    8: "#6366f1",  # RVB - Indigo
}

APP_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #15171c;
    color: #e5e7eb;
    font-family: "Inter", "Cantarell", "Noto Sans", "Ubuntu", sans-serif;
    font-size: 13px;
}

QFrame#TopBar {
    background-color: #1c1f26;
    border-bottom: 1px solid #2b303b;
}

QFrame#Card, QGroupBox {
    background-color: #1c1f26;
    border: 1px solid #2b303b;
    border-radius: 8px;
}

QGroupBox {
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
    color: #cbd5e1;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #f59e0b;
}

QPushButton {
    background-color: #262b36;
    border: 1px solid #384050;
    border-radius: 6px;
    padding: 6px 12px;
    color: #f3f4f6;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #303746;
    border-color: #4b5568;
}

QPushButton:pressed {
    background-color: #1f242e;
}

QPushButton:disabled {
    background-color: #1b1e25;
    color: #64748b;
    border-color: #262b35;
}

QPushButton[accent="true"] {
    background-color: #d97706;
    border-color: #f59e0b;
    color: #ffffff;
    font-weight: 600;
}

QPushButton[accent="true"]:hover {
    background-color: #ea8a12;
}

QPushButton[danger="true"] {
    background-color: #7f1d1d;
    border-color: #b91c1c;
    color: #fecaca;
}

QPushButton[danger="true"]:hover {
    background-color: #991b1b;
}

QPushButton:checked {
    background-color: #0284c7;
    border-color: #38bdf8;
    color: #ffffff;
}

QLineEdit, QSpinBox, QComboBox {
    background-color: #111318;
    border: 1px solid #323846;
    border-radius: 5px;
    padding: 5px 8px;
    color: #f3f4f6;
    selection-background-color: #d97706;
}

QLineEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: #f59e0b;
}

QComboBox::drop-down {
    border: none;
    width: 22px;
}

QComboBox QAbstractItemView {
    background-color: #1c1f26;
    border: 1px solid #3b4252;
    selection-background-color: #d97706;
    selection-color: #ffffff;
    outline: none;
}

QListWidget, QTableWidget, QTreeWidget {
    background-color: #111318;
    border: 1px solid #2b303b;
    border-radius: 6px;
    outline: none;
    alternate-background-color: #161920;
}

QListWidget::item {
    padding: 6px 8px;
    border-radius: 4px;
}

QListWidget::item:selected {
    background-color: #d97706;
    color: #ffffff;
    font-weight: 600;
}

QListWidget::item:hover:!selected {
    background-color: #232833;
}

QTabWidget::pane {
    border: 1px solid #2b303b;
    border-radius: 8px;
    background-color: #181b21;
    top: -1px;
}

QTabBar::tab {
    background-color: #1d2129;
    color: #9ca3af;
    border: 1px solid #2b303b;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 8px 16px;
    margin-right: 3px;
    font-weight: 500;
}

QTabBar::tab:selected {
    background-color: #262b36;
    color: #f59e0b;
    font-weight: 600;
    border-color: #3f4758;
}

QTabBar::tab:hover:!selected {
    color: #e5e7eb;
}

QSlider::groove:horizontal {
    height: 6px;
    background: #272c37;
    border-radius: 3px;
}

QSlider::handle:horizontal {
    background: #f59e0b;
    width: 14px;
    height: 14px;
    margin: -4px 0;
    border-radius: 7px;
}

QSlider::sub-page:horizontal {
    background: #d97706;
    border-radius: 3px;
}

QCheckBox {
    spacing: 6px;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #4b5568;
    background: #111318;
}

QCheckBox::indicator:checked {
    background: #f59e0b;
    border-color: #fbbf24;
}

QProgressBar {
    background-color: #111318;
    border: 1px solid #323846;
    border-radius: 5px;
    text-align: center;
    height: 18px;
}

QProgressBar::chunk {
    background-color: #f59e0b;
    border-radius: 4px;
}

QScrollBar:vertical {
    background: #14171d;
    width: 10px;
    margin: 0;
}

QScrollBar::handle:vertical {
    background: #333a48;
    min-height: 24px;
    border-radius: 5px;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}

QStatusBar {
    background-color: #111318;
    border-top: 1px solid #2b303b;
    color: #9ca3af;
}
"""
