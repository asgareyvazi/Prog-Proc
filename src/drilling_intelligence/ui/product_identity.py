"""Single source of truth for the public Prog-Proc desktop identity.

The installed Python distribution and import package retain their historical names for
compatibility. User-facing launchers, window metadata, diagnostics, and the Windows installer
must use the constants in this module.
"""

from __future__ import annotations

PRODUCT_NAME = "Prog-Proc"
PRODUCT_DISPLAY_NAME = "Prog-Proc Drilling Program & Procedure Authoring"
PRODUCT_DESCRIPTION = (
    "Create, revise, review, approve, and export drilling programs and operational procedures."
)
ORGANIZATION_NAME = "Prog-Proc"
DESKTOP_COMMAND = "prog-proc"
LEGACY_DESKTOP_COMMAND = "drillintel-ui"
# QSettings derives its default namespace from QApplication.applicationName().  Keep the
# historical value during the public rebrand so existing workstation settings do not silently
# move to a new registry key.  applicationDisplayName remains the current user-facing identity.
LEGACY_SETTINGS_APPLICATION_NAME = "Prog-Proc Review Workbench"

__all__ = [
    "DESKTOP_COMMAND",
    "LEGACY_DESKTOP_COMMAND",
    "LEGACY_SETTINGS_APPLICATION_NAME",
    "ORGANIZATION_NAME",
    "PRODUCT_DESCRIPTION",
    "PRODUCT_DISPLAY_NAME",
    "PRODUCT_NAME",
]
