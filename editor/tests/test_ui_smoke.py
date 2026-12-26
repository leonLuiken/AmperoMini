"""Headless PySide6 UI integration test verifying MainWindow + all 5 tabs against the simulator."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ampero_editor.ui.main_window import MainWindow
from ampero_editor.ui.theme import APP_STYLESHEET


def test_main_window_full_interaction() -> None:
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(APP_STYLESHEET)

    win = MainWindow(auto_connect=True, force_simulator=True)
    win.show()
    app.processEvents()

    assert win.client.connected
    assert win._preset.name.startswith("WelcomeToAmpero")
    assert win.tabs.count() == 5

    # Switch through all 9 modules in the signal chain
    for mod_id in range(9):
        win._on_module_selected(mod_id)
        app.processEvents()

    # Toggle DLY on, pick Sweetie, toggle Sync ON
    win._on_module_toggled(7, True)
    win._on_module_selected(7)
    win._on_effect_changed(7, 0)
    win._on_param_changed(7, 0, 3, 1)  # Sync ON
    win._on_param_changed(7, 0, 2, 4)  # 1/4 subdivision
    assert win._simulator.running_preset.modules[7].params[3] == 1
    assert win._simulator.running_preset.modules[7].params[2] == 4

    # Reorder signal chain
    new_order = [3, 0, 1, 2, 4, 5, 6, 7, 8]
    win._on_chain_reordered(new_order)
    assert win._simulator.running_preset.signal_chain == new_order

    # Cycle through every tab and render
    for i in range(win.tabs.count()):
        win.tabs.setCurrentIndex(i)
        app.processEvents()

    # Select Factory preset F02 (idx=1)
    win._on_preset_selected(0, 1)
    app.processEvents()
    assert win._preset.bank == 0 and win._preset.patch == 1
    assert win._preset.name == "Sparkling OD"

    # Toggle Global EQ ON and adjust Mid Gain
    win._on_global_eq_on(True)
    win._on_global_eq_param(4, 18)
    assert win._simulator.globals.global_eq_on is True
    assert win._simulator.globals.global_eq_params[4] == 18

    win.close()
    app.processEvents()
