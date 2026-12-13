"""Public Prog-Proc desktop identity and console command contract.

The Python package and distribution keep their historical names for compatibility.
Only the public application identity and launcher commands are branded Prog-Proc.
"""

from __future__ import annotations

PRODUCT_NAME = "Prog-Proc"
PRODUCT_DISPLAY_NAME = "Prog-Proc — Drilling Program & Procedure Authoring"
PRODUCT_DESCRIPTION = "Author and control drilling programs and operational procedures."
ORGANIZATION_NAME = "Prog-Proc"

DESKTOP_COMMAND = "prog-proc-ui"
COMPATIBILITY_COMMANDS = ("prog-proc", "drillintel-ui")
DESKTOP_COMMANDS = (DESKTOP_COMMAND, *COMPATIBILITY_COMMANDS)

UI_INSTALL_INSTRUCTIONS = 'pip install "drilling-intelligence[ui]"'

__all__ = [
    "COMPATIBILITY_COMMANDS",
    "DESKTOP_COMMAND",
    "DESKTOP_COMMANDS",
    "ORGANIZATION_NAME",
    "PRODUCT_DESCRIPTION",
    "PRODUCT_DISPLAY_NAME",
    "PRODUCT_NAME",
    "UI_INSTALL_INSTRUCTIONS",
]
