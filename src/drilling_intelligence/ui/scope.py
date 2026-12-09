"""Prog-Proc focused desktop shell — default page visibility policy.

The Prog-Proc v1 identity is drilling program and operational procedure authoring. The
``MainWindow`` class still constructs every historical page so that offline tests of DDR,
NPT, mud, trajectory, engineering design and friends keep their coverage; those pages are
not deleted. This module describes which navigation entries are shown to the end user by
default and provides a single function the launcher calls after the window is built.

Behaviour:

* ``IN_SCOPE_NAVIGATION`` is the authoritative allow-list for v1 users.
* ``apply_default_focused_shell(window)`` hides out-of-scope navigation rows using
  ``QListWidgetItem.setHidden(True)``. Hiding preserves:
    - the 1:1 ``navigation row ↔ pages index`` mapping that existing UI tests rely on;
    - programmatic access via ``navigation.setCurrentRow(row)``;
    - every widget object constructed inside ``_build_pages``;
    - every connected signal/slot.
* Setting ``PROGPROC_SHOW_ALL_PAGES=1`` in the environment opts back into the legacy
  navigation (every historical page visible). It is intended for legacy regression work
  and offscreen tests that explicitly need a hidden page to be visible.

No existing code is removed and no page object is destroyed. Only the user-visible
default navigation changes.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - type-check only
    from .main_window import MainWindow


LEGACY_SHELL_ENV = "PROGPROC_SHOW_ALL_PAGES"

# Default-visible navigation entries for the Prog-Proc v1 focused desktop shell.
#
# Scope anchor (DEVELOPMENT_STATUS.md, Phase 2 target):
#   "default navigation exposes only Program/Procedure authoring, sources, templates,
#    export, audit/provenance".
#
# Anything not listed here is still built by MainWindow._build_pages — it is simply
# hidden from the navigation list on startup.
IN_SCOPE_NAVIGATION: tuple[str, ...] = (
    "Overview",
    "Well Workspace",
    "Intake",
    "Program Builder",
    "Procedure Builder",
    "Template Library",
    "Source Extraction",
    "Document Center",
    "Import & Export",
)


def _legacy_shell_requested() -> bool:
    """Return True when the environment asks for the full legacy shell."""

    value = os.environ.get(LEGACY_SHELL_ENV, "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def apply_default_focused_shell(window: "MainWindow") -> None:
    """Hide out-of-scope navigation rows on a constructed Prog-Proc main window.

    This function is idempotent. Calling it a second time does not re-hide pages that
    were manually re-shown by the owner. It never touches the ``pages`` ``QStackedWidget``
    and never disconnects any signal.

    When the ``PROGPROC_SHOW_ALL_PAGES`` environment variable is set to a truthy value
    the function is a no-op: every row remains visible and the Phase 2 selection resets
    to the first navigation row so the visible workspace is deterministic.
    """

    if _legacy_shell_requested():
        if window.navigation.count() > 0:
            window.navigation.setCurrentRow(0)
        return

    allow_list = frozenset(IN_SCOPE_NAVIGATION)
    first_visible_row: int | None = None
    for row in range(window.navigation.count()):
        item = window.navigation.item(row)
        if item is None:  # pragma: no cover - defensive; Qt never returns None here
            continue
        in_scope = item.text() in allow_list
        item.setHidden(not in_scope)
        if in_scope and first_visible_row is None:
            first_visible_row = row

    if first_visible_row is not None:
        window.navigation.setCurrentRow(first_visible_row)


__all__ = [
    "IN_SCOPE_NAVIGATION",
    "LEGACY_SHELL_ENV",
    "apply_default_focused_shell",
]
