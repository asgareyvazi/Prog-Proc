"""Prog-Proc's optional desktop application entry point.

The parser and product metadata are deliberately Qt-free. The supported command is
``prog-proc-ui``; ``prog-proc`` and ``drillintel-ui`` remain console-script aliases.
All entry points report the same primary parser identity.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from .product_identity import (
    DESKTOP_COMMAND,
    ORGANIZATION_NAME,
    PRODUCT_DESCRIPTION,
    PRODUCT_DISPLAY_NAME,
    PRODUCT_NAME,
    UI_INSTALL_INSTRUCTIONS,
)


def build_parser() -> argparse.ArgumentParser:
    """Build the public launcher parser without importing Qt."""
    parser = argparse.ArgumentParser(
        prog=DESKTOP_COMMAND,
        description=PRODUCT_DESCRIPTION,
    )
    parser.add_argument("--workspace", "-w", help="existing Prog-Proc workspace directory")
    parser.add_argument("--well", help="well id or name to select after opening")
    parser.add_argument("--config", help="optional existing global settings TOML")
    return parser


def _runtime_diagnostic(exc: BaseException) -> str:
    return (
        f"{PRODUCT_NAME} could not start its desktop runtime. Install the optional UI "
        f"dependencies with `{UI_INSTALL_INSTRUCTIONS}` and ensure the host has its "
        f"Qt/OpenGL runtime libraries. ({exc})"
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Start the desktop application and run the production Qt shutdown path."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(arguments)

    try:
        # Qt is imported only for an actual application launch, never for --help,
        # package metadata, or a headless CLI import.
        from .lifetime import application_shutdown, create_application
        from .main_window import FOCUSED_NAVIGATION_MODE, MainWindow

        application = create_application([DESKTOP_COMMAND, *arguments])
    except (ImportError, OSError, RuntimeError) as exc:
        print(_runtime_diagnostic(exc), file=sys.stderr)
        return 2

    application.setApplicationName(PRODUCT_NAME)
    application.setApplicationDisplayName(PRODUCT_DISPLAY_NAME)
    application.setOrganizationName(ORGANIZATION_NAME)
    window = MainWindow(
        startup_workspace=args.workspace or "",
        startup_well=args.well or "",
        config_path=args.config or "",
        navigation_mode=FOCUSED_NAVIGATION_MODE,
    )
    window.setWindowTitle(PRODUCT_DISPLAY_NAME)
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
