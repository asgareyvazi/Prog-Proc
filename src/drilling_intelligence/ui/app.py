"""Prog-Proc's optional desktop application entry point.

The parser and product metadata are deliberately Qt-free. The supported command is
``prog-proc-ui``; ``prog-proc`` and ``drillintel-ui`` remain console-script aliases.
All entry points report the same primary parser identity.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from .product_identity import (
    DESKTOP_COMMAND,
    ORGANIZATION_NAME,
    PRODUCT_DESCRIPTION,
    PRODUCT_DISPLAY_NAME,
    PRODUCT_NAME,
    UI_INSTALL_INSTRUCTIONS,
)

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

    from .main_window import MainWindow


def build_parser() -> argparse.ArgumentParser:
    """Build the public launcher parser without importing Qt."""
    parser = argparse.ArgumentParser(
        prog=DESKTOP_COMMAND,
        description=PRODUCT_DESCRIPTION,
    )
    parser.add_argument(
        "--workspace",
        "-w",
        help=(
            "existing Prog-Proc workspace directory (default: the first-run "
            "workspace under the local app data directory)"
        ),
    )
    parser.add_argument("--well", help="well id or name to select after opening")
    parser.add_argument("--config", help="optional existing global settings TOML")
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help=(
            "build/install self-check: open the shell, create and open a throwaway "
            "workspace under the local app data directory, then exit (0 = pass)"
        ),
    )
    return parser


def _runtime_diagnostic(exc: BaseException) -> str:
    return (
        f"{PRODUCT_NAME} could not start its desktop runtime. Install the optional UI "
        f"dependencies with `{UI_INSTALL_INSTRUCTIONS}` and ensure the host has its "
        f"Qt/OpenGL runtime libraries. ({exc})"
    )


def _build_window(args: argparse.Namespace) -> MainWindow:
    """Construct the focused main window the single way the launcher allows.

    The normal launch and ``--smoke-test`` both go through here so the focused
    navigation policy has exactly one construction site to enforce.
    """
    from .main_window import FOCUSED_NAVIGATION_MODE, MainWindow

    window = MainWindow(
        startup_workspace=args.workspace or "",
        startup_well=args.well or "",
        config_path=args.config or "",
        navigation_mode=FOCUSED_NAVIGATION_MODE,
    )
    window.setWindowTitle(PRODUCT_DISPLAY_NAME)
    return window


def _smoke_self_check() -> None:
    """Create and open a throwaway workspace; raise if the platform cannot.

    This is the packaged-app proof: engine build, schema ensure and the workspace
    layout must all work from the frozen bundle. It uses no Qt, so it is testable
    without a display. The throwaway tree lives under the local app data directory
    when the platform has one, which is where an installed copy must be writable.
    """
    import shutil
    import tempfile
    from pathlib import Path

    from ..config.settings import Settings
    from ..wells.workspace import Workspace

    base = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir())
    home = base / "Prog-Proc"
    home.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="smoke-", dir=home))
    try:
        workspace = Workspace.open(root / "workspace", Settings.load(None), create=True)
        try:
            _ = workspace.database  # forces the engine build and schema ensure
            if workspace.migration is None:
                raise RuntimeError("schema status missing after workspace open")
            if not workspace.database_path.is_file():
                raise RuntimeError(f"workspace database was not created: {workspace.database_path}")
        finally:
            workspace.close()
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _write_smoke_failure(failure: Exception) -> None:
    """Leave a diagnostic where an unattended runner can collect it."""
    import tempfile
    import traceback
    from pathlib import Path

    text = "".join(traceback.format_exception(failure))
    try:
        Path(tempfile.gettempdir()).joinpath("prog-proc-smoke-failure.log").write_text(
            text, encoding="utf-8"
        )
    except OSError:
        pass
    if sys.stderr is not None:
        print(f"smoke-test failed: {failure!r}", file=sys.stderr)


def _default_workspace_root() -> Path:
    """Resolve the first-run default workspace root for this platform.

    ``PROG_PROC_DEFAULT_WORKSPACE`` overrides the location (tests and portable
    installs). Otherwise the root lives under the platform's local application
    data directory — ``%LOCALAPPDATA%\\Prog-Proc\\workspace`` on Windows and
    ``$XDG_DATA_HOME/Prog-Proc/workspace`` (falling back to
    ``~/.local/share/Prog-Proc/workspace``) elsewhere. This is the "local app
    data workspace defaults" clause of the B-007 audit row.
    """
    override = os.environ.get("PROG_PROC_DEFAULT_WORKSPACE")
    if override:
        return Path(override)
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        base = Path(local_app_data)
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / PRODUCT_NAME / "workspace"


def _ensure_default_workspace() -> str:
    """Create (or validate) the first-run default workspace; ``""`` on failure.

    An installed copy must start usable (B-007: first-run automatic
    default-workspace creation). A failure never blocks the launch: it is
    reported on stderr and the shell opens without a workspace, exactly as
    before this default existed. The schema is stamped here on creation, the
    same installed-wheel contract the ``--smoke-test`` self-check proves.
    """
    from ..config.settings import Settings
    from ..wells.workspace import Workspace

    root = _default_workspace_root()
    try:
        workspace = Workspace.open(root, Settings.load(None), create=not root.exists())
        try:
            _ = workspace.database  # stamp the schema on first run, like the installed wheel
        finally:
            workspace.close()
    except Exception as exc:  # noqa: BLE001 - a failed default degrades to the empty shell, never a blocked launch
        print(
            f"{PRODUCT_NAME} could not prepare the default workspace at {root}: {exc}",
            file=sys.stderr,
        )
        return ""
    return str(root)


def _run_smoke(arguments: list[str], args: argparse.Namespace) -> int:
    """Run the packaged self-check with every failure converted to an exit code.

    A windowed bundle must never raise past this function: an unhandled exception
    would open an error dialog that can block an unattended installer smoke run.
    """
    failure: Exception | None = None
    code = 1
    application: QApplication | None = None
    window: MainWindow | None = None
    try:
        from .lifetime import application_shutdown, create_application

        application = create_application([DESKTOP_COMMAND, *arguments])
        application.setApplicationName(PRODUCT_NAME)
        application.setApplicationDisplayName(PRODUCT_DISPLAY_NAME)
        application.setOrganizationName(ORGANIZATION_NAME)
        window = _build_window(args)
        window.show()
        application.processEvents()
        _smoke_self_check()
        code = 0
    except Exception as exc:  # noqa: BLE001 - the smoke contract is an exit code, never a dialog
        failure = exc
        code = 1
    finally:
        if application is not None:
            from .lifetime import application_shutdown

            code = int(application_shutdown(application, code))
        del window
    if failure is not None:
        _write_smoke_failure(failure)
    return code


def main(argv: Sequence[str] | None = None) -> int:
    """Start the desktop application and run the production Qt shutdown path."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(arguments)

    if args.smoke_test:
        return _run_smoke(arguments, args)

    try:
        # Qt is imported only for an actual application launch, never for --help,
        # package metadata, or a headless CLI import.
        from .lifetime import application_shutdown, create_application

        application = create_application([DESKTOP_COMMAND, *arguments])
    except (ImportError, OSError, RuntimeError) as exc:
        print(_runtime_diagnostic(exc), file=sys.stderr)
        return 2

    application.setApplicationName(PRODUCT_NAME)
    application.setApplicationDisplayName(PRODUCT_DISPLAY_NAME)
    application.setOrganizationName(ORGANIZATION_NAME)
    if not args.workspace:
        # First-run default (B-007): a bare launch starts in the workspace under
        # local app data; an explicit --workspace always wins.
        args.workspace = _ensure_default_workspace()
    window = _build_window(args)
    window.show()
    code = int(application.exec())
    # Do not return while a top-level widget is still valid. This is the same
    # production shutdown used by the external-quit and bounded-shutdown proofs.
    exit_code = application_shutdown(application, code)
    del window
    return exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


__all__ = ["build_parser", "main"]
