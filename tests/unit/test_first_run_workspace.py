"""First-run default workspace under local app data (Phase 0 audit B-007).

The launcher creates a usable workspace automatically on a bare start so an
installed copy never opens an empty shell (B-007: "first-run automatic
default-workspace creation"). Failure degrades to the empty shell.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, Mock, patch


def test_default_workspace_root_prefers_the_env_override(tmp_path: Path, monkeypatch) -> None:
    from drilling_intelligence.ui.app import _default_workspace_root

    target = tmp_path / "portable-workspace"
    monkeypatch.setenv("PROG_PROC_DEFAULT_WORKSPACE", str(target))
    assert _default_workspace_root() == target


def test_default_workspace_root_uses_localappdata_on_windows(tmp_path: Path, monkeypatch) -> None:
    from drilling_intelligence.ui.app import _default_workspace_root

    monkeypatch.delenv("PROG_PROC_DEFAULT_WORKSPACE", raising=False)
    local_app_data = tmp_path / "AppData" / "Local"
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
    assert _default_workspace_root() == local_app_data / "Prog-Proc" / "workspace"


def test_default_workspace_root_uses_xdg_data_home_elsewhere(tmp_path: Path, monkeypatch) -> None:
    from drilling_intelligence.ui.app import _default_workspace_root

    monkeypatch.delenv("PROG_PROC_DEFAULT_WORKSPACE", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    xdg = tmp_path / "xdg-data"
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
    assert _default_workspace_root() == xdg / "Prog-Proc" / "workspace"


def test_default_workspace_root_falls_back_to_the_home_share_directory(
    tmp_path: Path, monkeypatch
) -> None:
    from drilling_intelligence.ui.app import _default_workspace_root

    for name in ("PROG_PROC_DEFAULT_WORKSPACE", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert _default_workspace_root() == tmp_path / ".local" / "share" / "Prog-Proc" / "workspace"


def test_ensure_creates_marker_and_stamps_the_schema(tmp_path: Path, monkeypatch) -> None:
    from drilling_intelligence.config.settings import Settings
    from drilling_intelligence.ui.app import _ensure_default_workspace
    from drilling_intelligence.wells.workspace import Workspace

    root = tmp_path / "first-run"
    monkeypatch.setenv("PROG_PROC_DEFAULT_WORKSPACE", str(root))
    assert _ensure_default_workspace() == str(root)
    assert (root / "workspace.toml").is_file()
    reopened = Workspace.open(root, Settings.load(None), create=False)
    try:
        _ = reopened.database  # opening re-runs ensure_schema against the stamped schema
        assert reopened.migration is not None
    finally:
        reopened.close()


def test_ensure_is_idempotent_for_an_existing_workspace(tmp_path: Path, monkeypatch) -> None:
    from drilling_intelligence.config.settings import Settings
    from drilling_intelligence.ui.app import _ensure_default_workspace
    from drilling_intelligence.wells.workspace import Workspace

    root = tmp_path / "existing"
    Workspace.create(root, Settings.load(None))
    monkeypatch.setenv("PROG_PROC_DEFAULT_WORKSPACE", str(root))
    assert _ensure_default_workspace() == str(root)
    assert _ensure_default_workspace() == str(root)  # second launch is a no-op reuse


def test_ensure_refuses_to_hijack_a_foreign_markerless_directory(
    tmp_path: Path, monkeypatch
) -> None:
    from drilling_intelligence.ui.app import _ensure_default_workspace

    foreign = tmp_path / "not-a-workspace"
    foreign.mkdir()
    monkeypatch.setenv("PROG_PROC_DEFAULT_WORKSPACE", str(foreign))
    assert _ensure_default_workspace() == ""  # degrade; never write into a foreign directory


def test_ensure_degrades_to_the_empty_shell_when_creation_fails(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    from drilling_intelligence.ui.app import _ensure_default_workspace

    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a directory", encoding="utf-8")
    monkeypatch.setenv("PROG_PROC_DEFAULT_WORKSPACE", str(blocker / "workspace"))
    assert _ensure_default_workspace() == ""
    assert "could not prepare the default workspace" in capsys.readouterr().err


def _run_main_with_mocked_qt(argv: list[str]) -> tuple[dict, int]:
    """Run the launcher with Qt mocked; return the MainWindow kwargs and exit code."""
    from drilling_intelligence.ui import app as launcher

    application = MagicMock()
    application.exec.return_value = 0
    window = MagicMock()
    window_class = Mock(return_value=window)
    lifetime_module = ModuleType("drilling_intelligence.ui.lifetime")
    lifetime_module.create_application = Mock(return_value=application)  # type: ignore[attr-defined]
    lifetime_module.application_shutdown = Mock(return_value=0)  # type: ignore[attr-defined]
    window_module = ModuleType("drilling_intelligence.ui.main_window")
    window_module.MainWindow = window_class  # type: ignore[attr-defined]
    window_module.FOCUSED_NAVIGATION_MODE = "focused"  # type: ignore[attr-defined]

    with patch.dict(
        sys.modules,
        {
            "drilling_intelligence.ui.lifetime": lifetime_module,
            "drilling_intelligence.ui.main_window": window_module,
        },
    ):
        code = launcher.main(argv)
    lifetime_module.application_shutdown.assert_called_once_with(application, 0)  # type: ignore[attr-defined]
    return window_class.call_args.kwargs, code


def test_main_opens_the_default_workspace_on_a_bare_launch(tmp_path: Path, monkeypatch) -> None:
    default_root = tmp_path / "default"
    monkeypatch.setenv("PROG_PROC_DEFAULT_WORKSPACE", str(default_root))
    kwargs, code = _run_main_with_mocked_qt([])
    assert code == 0
    assert kwargs["startup_workspace"] == str(default_root)
    assert (default_root / "workspace.toml").is_file()


def test_main_keeps_an_explicit_workspace_and_skips_the_default(
    tmp_path: Path, monkeypatch
) -> None:
    default_root = tmp_path / "default"
    monkeypatch.setenv("PROG_PROC_DEFAULT_WORKSPACE", str(default_root))
    kwargs, code = _run_main_with_mocked_qt(["--workspace", "explicit-ws"])
    assert code == 0
    assert kwargs["startup_workspace"] == "explicit-ws"
    assert not default_root.exists()  # an explicit --workspace wins; nothing is created


def test_main_still_launches_when_the_default_workspace_cannot_be_created(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a directory", encoding="utf-8")
    monkeypatch.setenv("PROG_PROC_DEFAULT_WORKSPACE", str(blocker / "workspace"))
    kwargs, code = _run_main_with_mocked_qt([])
    assert code == 0
    assert kwargs["startup_workspace"] == ""  # degrade to the empty shell, never crash
    assert "could not prepare the default workspace" in capsys.readouterr().err
