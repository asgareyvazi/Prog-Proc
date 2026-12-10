"""Prog-Proc desktop application entry point.

Qt imports remain lazy so metadata and command help work on systems where the optional desktop
runtime is not installed. The historical ``drillintel-ui`` entry point remains as a compatibility
alias; the supported public command is ``prog-proc``.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from .product_identity import (
    DESKTOP_COMMAND,
    LEGACY_SETTINGS_APPLICATION_NAME,
    ORGANIZATION_NAME,
    PRODUCT_DESCRIPTION,
    PRODUCT_DISPLAY_NAME,
    PRODUCT_NAME,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=DESKTOP_COMMAND,
        description=PRODUCT_DESCRIPTION,
    )
    parser.add_argument("--workspace", "-w", help="existing Prog-Proc workspace directory")
    parser.add_argument("--well", help="well id or name to select after opening")
    parser.add_argument("--config", help="optional existing global settings TOML")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        from .lifetime import application_shutdown, create_application
        from .main_window import MainWindow
        from .program_guard import install_program_guard
        from .scope import apply_default_focused_shell
    except (ImportError, OSError, RuntimeError) as exc:
        print(
            f"{PRODUCT_NAME} could not load its desktop runtime. Install the optional UI "
            'dependencies with `pip install "drilling-intelligence[ui]"` and ensure Windows '
            f"has its Qt/OpenGL runtime libraries ({exc}).",
            file=sys.stderr,
        )
        return 2

    app = create_application([DESKTOP_COMMAND, *(argv or sys.argv[1:])])
    # applicationName is the QSettings namespace: keep the historical value so existing
    # workstation settings survive the rebrand. The visible brand is the display name.
    app.setApplicationName(LEGACY_SETTINGS_APPLICATION_NAME)
    app.setApplicationDisplayName(PRODUCT_DISPLAY_NAME)
    app.setOrganizationName(ORGANIZATION_NAME)
    # Phase 3: the Program Builder readiness guard must be installed before any page is built,
    # so every button connection reaches the guarded approval path.
    install_program_guard()
    window = MainWindow(
        startup_workspace=args.workspace or "",
        startup_well=args.well or "",
        config_path=args.config or "",
    )
    window.setWindowTitle(PRODUCT_DISPLAY_NAME)
    # Phase 2: the default shell exposes only Program/Procedure authoring pages. Out-of-scope
    # pages stay constructed (nothing is deleted) and are reachable with PROGPROC_SHOW_ALL_PAGES=1.
    apply_default_focused_shell(window)
    window.show()
    code = int(app.exec())
    # Do not return while a top-level widget is still valid. This is the same
    # production shutdown the external-quit test runs after exec() returns.
    exit_code = application_shutdown(app, code)
    del window
    return exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


__all__ = ["build_parser", "main"]
