"""Real offscreen Qt integration for the Prog-Proc launcher lifecycle."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.ui
def test_launcher_starts_real_qt_window_and_uses_production_shutdown(qt_app) -> None:
    """Launch a fresh process so QApplication startup and teardown are genuine."""
    assert qt_app is not None
    script = r"""
import json
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMainWindow
from drilling_intelligence.ui import app as launcher
from drilling_intelligence.ui import lifetime

real_create = lifetime.create_application
real_shutdown = lifetime.application_shutdown
evidence = {}

def create_and_schedule_quit(argv):
    application = real_create(argv)
    QTimer.singleShot(0, application.quit)
    return application

def record_shutdown(application, code):
    evidence['application_name'] = application.applicationName()
    evidence['display_name'] = application.applicationDisplayName()
    evidence['organization_name'] = application.organizationName()
    # topLevelWidgets() also returns Qt's popup frames. The launcher's
    # MainWindow is not guaranteed to be the last entry, so select it by type.
    windows = QApplication.topLevelWidgets()
    main_windows = [widget for widget in windows if isinstance(widget, QMainWindow)]
    evidence['top_level_widget_count'] = len(windows)
    evidence['main_window_count'] = len(main_windows)
    evidence['main_window_visible'] = main_windows[0].isVisible() if main_windows else False
    evidence['window_title'] = main_windows[0].windowTitle() if main_windows else None
    evidence['shutdown_input'] = code
    result = real_shutdown(application, code)
    evidence['shutdown_result'] = result
    return result

lifetime.create_application = create_and_schedule_quit
lifetime.application_shutdown = record_shutdown
exit_code = launcher.main([])
evidence['exit_code'] = exit_code
print('PROG_PROC_LAUNCHER ' + json.dumps(evidence, sort_keys=True))
sys.exit(exit_code)
"""
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"
    assert "Traceback" not in result.stderr
    line = next(
        (entry for entry in result.stdout.splitlines() if entry.startswith("PROG_PROC_LAUNCHER ")),
        None,
    )
    assert line is not None, result.stdout
    evidence = json.loads(line.removeprefix("PROG_PROC_LAUNCHER "))
    assert evidence["application_name"] == "Prog-Proc"
    assert evidence["display_name"].startswith("Prog-Proc")
    assert evidence["organization_name"] == "Prog-Proc"
    assert evidence["main_window_count"] == 1
    assert evidence["main_window_visible"] is True
    assert evidence["window_title"] is not None
    assert evidence["window_title"].startswith("Prog-Proc")
    assert evidence["shutdown_input"] == 0
    assert evidence["shutdown_result"] == 0
    assert evidence["exit_code"] == 0
