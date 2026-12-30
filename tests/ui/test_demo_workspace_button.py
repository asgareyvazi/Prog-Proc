"""The Demo button builds and opens the SYNTHETIC workspace without an error dialog.

Phase 0.1 acceptance: clicking "New SYNTHETIC demo workspace..." must create the workspace,
open it, and leave the synthetic label visible.  The build itself is proven without Qt in
tests/integration/test_demo_workspace.py.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.ui


def test_demo_button_builds_and_opens_the_synthetic_workspace(
    qt_app, tmp_path, monkeypatch
) -> None:
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from drilling_intelligence.ui.lifetime import release_top_level_widgets
    from drilling_intelligence.ui.main_window import FOCUSED_NAVIGATION_MODE, MainWindow

    errors: list[tuple] = []
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path))
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: errors.append(a))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: errors.append(a))

    window = MainWindow(navigation_mode=FOCUSED_NAVIGATION_MODE)
    try:
        window.demo_button.click()
        qt_app.processEvents()
        assert not errors, errors
        assert window.controller.workspace is not None
        # The status label is transient: a later intake refresh overwrites it (CI cp3.14 saw
        # "Intake queue contains 0 item(s)."), so the durable proof is the workspace label.
        assert "SYNTHETIC" in window.workspace_label.text()
    finally:
        window.close()
        release_top_level_widgets(qt_app)
        qt_app.processEvents()
