"""The Settings page's "Copy diagnostics" button (the report itself is tested in test_doctor.py)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtGui import QGuiApplication                      # noqa: E402
from PySide6.QtWidgets import QMessageBox                      # noqa: E402

from gui.widgets.settings_tab import SettingsRow, SettingsTab  # noqa: E402


class _Shell:
    def status(self):
        from excmp.shellmenu import Status
        return Status(installed=False, stale=False, missing=["x"], found=[])


def _tab(qtbot):
    tab = SettingsTab({}, Path("."), shell=_Shell(), shell_supported=True)
    qtbot.addWidget(tab)
    return tab


def test_settings_has_a_button_that_copies_the_report_and_says_so(qtbot, monkeypatch):
    def no_dialogs(*a, **k):
        raise AssertionError("a modal dialog was opened")

    for name in ("exec", "information", "warning", "critical", "question", "about"):
        monkeypatch.setattr(QMessageBox, name, no_dialogs)
    tab = _tab(qtbot)
    QGuiApplication.clipboard().setText("")
    tab.diagnostics_button.click()
    pasted = QGuiApplication.clipboard().text()
    assert pasted.startswith("ExtremeCompressor ") and "Windows" in pasted
    assert "copied" in tab.diagnostics_state.text().lower() and "bug report" in tab.diagnostics_state.text().lower()
    assert tab.diagnostics_button.accessibleDescription()


def test_the_settings_search_finds_it(qtbot):
    tab = _tab(qtbot)
    tab.search.setText("diagnostics")
    assert [c.title for c in tab.findChildren(SettingsRow) if not c.isHidden()] == ["Diagnostics"]
