"""Real offscreen Qt integration for the Prog-Proc launcher lifecycle."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

#: The launcher must open the focused Prog-Proc shell, not the historical
#: full review workbench. Keep this list in sync with FOCUSED_NAVIGATION.
FOCUSED_LABELS = (
    "Well Workspace",
    "Intake",
    "Document Center",
    "Source Extraction",
    "Program Builder",
    "Procedure Builder",
    "Template Library",
    "Import & Export",
    "Evidence",
    "History",
)


@pytest.mark.ui
def test_launcher_starts_real_qt_window_and_uses_production_shutdown(qt_app, tmp_path) -> None:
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
    main_window = main_windows[0] if main_windows else None
    evidence['top_level_widget_count'] = len(windows)
    evidence['main_window_count'] = len(main_windows)
    evidence['main_window_visible'] = main_window.isVisible() if main_window else False
    evidence['window_title'] = main_window.windowTitle() if main_window else None
    evidence['navigation_mode'] = getattr(main_window, 'navigation_mode', None)
    evidence['navigation_labels'] = (
        [main_window.navigation.item(i).text() for i in range(main_window.navigation.count())]
        if main_window is not None else []
    )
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
    # This test only proves the launch/shutdown contract; keep the first-run
    # default workspace (B-007) inside the sandbox instead of the real profile.
    env["PROG_PROC_DEFAULT_WORKSPACE"] = str(tmp_path / "launcher-ws")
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
    assert evidence["navigation_mode"] == "focused"
    assert tuple(evidence["navigation_labels"]) == FOCUSED_LABELS
    assert "Daily DDR" not in evidence["navigation_labels"]
    assert "Mud Engineering" not in evidence["navigation_labels"]
    assert "Trajectory" not in evidence["navigation_labels"]
    assert "AI Copilot" not in evidence["navigation_labels"]
    assert evidence["shutdown_input"] == 0
    assert evidence["shutdown_result"] == 0
    assert evidence["exit_code"] == 0


@pytest.mark.ui
def test_launcher_smoke_test_flag_runs_the_packaged_self_check(qt_app, tmp_path) -> None:
    """``--smoke-test`` opens the real shell, builds a workspace under the local
    app data directory, cleans it up, and exits 0 - the exact contract the
    installed EXE must satisfy in the CI installer smoke."""
    # Same Qt-availability gate as every other real-Qt test in this suite: the
    # shared fixture skips when QtWidgets cannot load (e.g. the cp3.14 leg,
    # which has no PySide6 wheel), exactly like the sibling test above.
    assert qt_app is not None
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["LOCALAPPDATA"] = str(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from drilling_intelligence.ui.app import main; "
            "sys.exit(main(['--smoke-test']))",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"
    assert "Traceback" not in result.stderr
    home = tmp_path / "Prog-Proc"
    assert home.is_dir(), "smoke must use the local app data directory"
    assert list(home.iterdir()) == [], "smoke workspace tree must be cleaned up"


@pytest.mark.ui
def test_first_run_default_workspace_is_created_and_opened(qt_app, tmp_path) -> None:
    """A bare launch creates the local-app-data default workspace and opens it.

    Phase 0 audit B-007 first-run clause: an installed copy must never open an
    empty shell because no ``--workspace`` was given. The default is created
    under local app data (here redirected into the sandbox), and the window
    actually shows it in the workspace label.
    """
    assert qt_app is not None
    default_root = tmp_path / "default-ws"
    script = r"""
import json
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMainWindow
from drilling_intelligence.ui import app as launcher
from drilling_intelligence.ui import lifetime
from drilling_intelligence.ui import main_window as mw_mod

real_create = lifetime.create_application
real_shutdown = lifetime.application_shutdown
real_window_cls = mw_mod.MainWindow
evidence = {}

def create_and_schedule_quit(argv):
    application = real_create(argv)
    # The production open path runs on a queued 0 ms timer; quit well after it
    # so the window really shows the default workspace before teardown.
    QTimer.singleShot(5000, application.quit)
    return application

def record_shutdown(application, code):
    result = real_shutdown(application, code)
    evidence['shutdown_result'] = result
    return result

class SpyWindow(real_window_cls):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        QTimer.singleShot(2500, self._record)

    def _record(self):
        windows = QApplication.topLevelWidgets()
        main_windows = [widget for widget in windows if isinstance(widget, QMainWindow)]
        evidence['main_window_count'] = len(main_windows)
        evidence['main_window_visible'] = self.isVisible()
        evidence['workspace_label'] = self.workspace_label.text()

lifetime.create_application = create_and_schedule_quit
lifetime.application_shutdown = record_shutdown
mw_mod.MainWindow = SpyWindow
exit_code = launcher.main([])
evidence['exit_code'] = exit_code
print('PROG_PROC_FIRST_RUN ' + json.dumps(evidence, sort_keys=True))
sys.exit(exit_code)
"""
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["PROG_PROC_DEFAULT_WORKSPACE"] = str(default_root)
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
    # The first-run creation happened on disk, under local app data.
    assert (default_root / "workspace.toml").is_file()
    line = next(
        (entry for entry in result.stdout.splitlines() if entry.startswith("PROG_PROC_FIRST_RUN ")),
        None,
    )
    assert line is not None, result.stdout
    evidence = json.loads(line.removeprefix("PROG_PROC_FIRST_RUN "))
    assert evidence["exit_code"] == 0
    assert evidence["shutdown_result"] == 0
    assert evidence["main_window_count"] == 1
    assert evidence["main_window_visible"] is True
    # ...and the window really opened that default workspace (label, not just disk).
    assert str(default_root) in evidence["workspace_label"], evidence
