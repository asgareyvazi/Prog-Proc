"""Executable contract tests for Prog-Proc's public desktop identity."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[2]


def test_product_identity_and_primary_parser_contract() -> None:
    from drilling_intelligence.ui.app import build_parser
    from drilling_intelligence.ui.product_identity import (
        COMPATIBILITY_COMMANDS,
        DESKTOP_COMMAND,
        DESKTOP_COMMANDS,
        ORGANIZATION_NAME,
        PRODUCT_DESCRIPTION,
        PRODUCT_DISPLAY_NAME,
        PRODUCT_NAME,
    )

    assert PRODUCT_NAME == "Prog-Proc"
    assert ORGANIZATION_NAME == "Prog-Proc"
    assert PRODUCT_DISPLAY_NAME.startswith("Prog-Proc")
    assert "Drilling Program" in PRODUCT_DISPLAY_NAME
    assert "Procedure" in PRODUCT_DISPLAY_NAME
    assert "program" in PRODUCT_DESCRIPTION.lower()
    assert "procedure" in PRODUCT_DESCRIPTION.lower()
    assert DESKTOP_COMMAND == "prog-proc-ui"
    assert COMPATIBILITY_COMMANDS == ("prog-proc", "drillintel-ui")
    assert DESKTOP_COMMANDS == ("prog-proc-ui", "prog-proc", "drillintel-ui")

    parser = build_parser()
    assert parser.prog == "prog-proc-ui"
    parsed = parser.parse_args(["--workspace", "ws", "--well", "W-1", "--config", "cfg.toml"])
    assert (parsed.workspace, parsed.well, parsed.config) == ("ws", "W-1", "cfg.toml")
    empty = parser.parse_args([])
    assert (empty.workspace, empty.well, empty.config) == (None, None, None)


def test_all_console_scripts_share_the_same_launcher_and_keep_package_name() -> None:
    from drilling_intelligence.ui.product_identity import DESKTOP_COMMANDS

    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = metadata["project"]
    scripts = project["scripts"]
    target = "drilling_intelligence.ui.app:main"
    assert {name: scripts[name] for name in DESKTOP_COMMANDS} == dict.fromkeys(
        DESKTOP_COMMANDS, target
    )
    assert project["name"] == "drilling-intelligence"
    description = project["description"].lower()
    keywords = {item.lower() for item in project["keywords"]}
    assert "drilling program" in description
    assert "operational procedures" in description
    assert not {"rag", "digital-twin", "knowledge-graph"} & keywords


def test_release_runtime_and_python_floor_are_locked_to_the_installer_pin() -> None:
    """B-008: the comment matches the installer lane; the floor stays >=3.11."""
    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = metadata["project"]
    assert project["requires-python"] == ">=3.11"
    pyproject_text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    comment = pyproject_text.split("requires-python", 1)[1]
    assert "ADR-64" in comment  # the release-runtime decision is cited at the pin
    assert "CPython 3.11" in comment
    assert "3.14" in comment  # compatibility lanes stay documented as non-release
    decisions = (ROOT / "docs" / "DECISIONS.md").read_text(encoding="utf-8")
    assert "## ADR-64" in decisions
    assert "release runtime" in decisions.lower()
    workflow = (ROOT / ".github" / "workflows" / "ci-installer.yml").read_text(encoding="utf-8")
    assert 'python-version: "3.11"' in workflow  # the shipped lane this ADR pins


def test_launcher_parser_imports_without_any_qt_module() -> None:
    script = r"""
import sys
class RejectQt:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'PySide6' or fullname.startswith('PySide6.') or fullname == 'shiboken6':
            raise AssertionError('headless launcher import requested Qt: ' + fullname)
sys.meta_path.insert(0, RejectQt())
from drilling_intelligence.ui.app import build_parser
parser = build_parser()
assert parser.prog == 'prog-proc-ui'
assert 'programs' in parser.description.lower()
assert 'procedures' in parser.description.lower()
assert not any(name == 'PySide6' or name.startswith('PySide6.') for name in sys.modules)
print(parser.format_help())
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert "usage: prog-proc-ui" in result.stdout
    assert "--workspace" in result.stdout


def test_main_applies_identity_forwards_arguments_and_calls_production_shutdown() -> None:
    from drilling_intelligence.ui import app as launcher
    from drilling_intelligence.ui.product_identity import (
        DESKTOP_COMMAND,
        ORGANIZATION_NAME,
        PRODUCT_DISPLAY_NAME,
        PRODUCT_NAME,
    )

    application = MagicMock()
    application.exec.return_value = 7
    window = MagicMock()
    create_application = Mock(return_value=application)
    shutdown = Mock(return_value=23)
    window_class = Mock(return_value=window)

    lifetime_module = ModuleType("drilling_intelligence.ui.lifetime")
    lifetime_module.create_application = create_application  # type: ignore[attr-defined]
    lifetime_module.application_shutdown = shutdown  # type: ignore[attr-defined]
    window_module = ModuleType("drilling_intelligence.ui.main_window")
    window_module.MainWindow = window_class  # type: ignore[attr-defined]
    window_module.FOCUSED_NAVIGATION_MODE = "focused"  # type: ignore[attr-defined]
    argv = ["--workspace", "workspace", "--well", "W-1", "--config", "settings.toml"]

    with patch.dict(
        sys.modules,
        {
            "drilling_intelligence.ui.lifetime": lifetime_module,
            "drilling_intelligence.ui.main_window": window_module,
        },
    ):
        assert launcher.main(argv) == 23

    create_application.assert_called_once_with([DESKTOP_COMMAND, *argv])
    application.setApplicationName.assert_called_once_with(PRODUCT_NAME)
    application.setApplicationDisplayName.assert_called_once_with(PRODUCT_DISPLAY_NAME)
    application.setOrganizationName.assert_called_once_with(ORGANIZATION_NAME)
    window_class.assert_called_once_with(
        startup_workspace="workspace",
        startup_well="W-1",
        config_path="settings.toml",
        navigation_mode="focused",
    )
    window.setWindowTitle.assert_called_once_with(PRODUCT_DISPLAY_NAME)
    window.show.assert_called_once_with()
    application.exec.assert_called_once_with()
    shutdown.assert_called_once_with(application, 7)


def test_missing_qt_returns_actionable_prog_proc_error_without_traceback(capsys) -> None:
    from drilling_intelligence.ui import app as launcher

    original_import = __import__

    def fail_desktop_import(name, *args, **kwargs):
        if "lifetime" in name or "main_window" in name:
            raise ImportError("Qt host library missing")
        return original_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=fail_desktop_import):
        result = launcher.main([])

    captured = capsys.readouterr()
    assert result == 2
    assert captured.out == ""
    assert "Prog-Proc" in captured.err
    assert "drilling-intelligence[ui]" in captured.err
    assert "Qt/OpenGL" in captured.err
    assert "Traceback" not in captured.err
