"""Offscreen contract tests for the Prog-Proc focused desktop shell (Phase 2).

The focused shell hides out-of-scope navigation rows; it never deletes a page and never
changes the navigation-row <-> stacked-page index mapping.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.ui

OUT_OF_SCOPE_TITLES = (
    "Batch DDR Import",
    "DDR Candidates",
    "Survey Import",
    "Trajectory",
    "Mud Engineering",
    "Mud Program & Hydraulics",
    "Daily DDR",
    "Operations & NPT",
    "Engineering Modules",
    "AI Copilot",
)


def _visible_titles(window) -> list[str]:
    return [
        window.navigation.item(row).text()
        for row in range(window.navigation.count())
        if not window.navigation.item(row).isHidden()
    ]


def test_default_focused_shell_shows_only_in_scope_pages(qt_app, monkeypatch) -> None:
    from drilling_intelligence.ui.main_window import MainWindow
    from drilling_intelligence.ui.scope import (
        IN_SCOPE_NAVIGATION,
        LEGACY_SHELL_ENV,
        apply_default_focused_shell,
    )

    monkeypatch.delenv(LEGACY_SHELL_ENV, raising=False)
    window = MainWindow()
    try:
        apply_default_focused_shell(window)
        visible = _visible_titles(window)
        assert set(visible) == set(IN_SCOPE_NAVIGATION)
        for title in OUT_OF_SCOPE_TITLES:
            assert title not in visible
        for required in ("Program Builder", "Procedure Builder", "Template Library"):
            assert required in visible
    finally:
        window.close()


def test_focused_shell_deletes_nothing_and_keeps_index_mapping(qt_app, monkeypatch) -> None:
    from drilling_intelligence.ui.main_window import MainWindow
    from drilling_intelligence.ui.scope import LEGACY_SHELL_ENV, apply_default_focused_shell

    monkeypatch.delenv(LEGACY_SHELL_ENV, raising=False)
    window = MainWindow()
    try:
        count_before = window.navigation.count()
        pages_before = window.pages.count()
        apply_default_focused_shell(window)
        assert window.navigation.count() == count_before
        assert window.pages.count() == pages_before
        # Hidden pages remain addressable programmatically, mapping row == page index.
        for row in range(window.navigation.count()):
            window.navigation.setCurrentRow(row)
            assert window.pages.currentIndex() == row
    finally:
        window.close()


def test_focused_shell_selects_a_visible_row(qt_app, monkeypatch) -> None:
    from drilling_intelligence.ui.main_window import MainWindow
    from drilling_intelligence.ui.scope import LEGACY_SHELL_ENV, apply_default_focused_shell

    monkeypatch.delenv(LEGACY_SHELL_ENV, raising=False)
    window = MainWindow()
    try:
        apply_default_focused_shell(window)
        current = window.navigation.currentItem()
        assert current is not None
        assert not current.isHidden()
    finally:
        window.close()


def test_legacy_flag_keeps_every_page_visible(qt_app, monkeypatch) -> None:
    from drilling_intelligence.ui.main_window import MainWindow
    from drilling_intelligence.ui.scope import LEGACY_SHELL_ENV, apply_default_focused_shell

    monkeypatch.setenv(LEGACY_SHELL_ENV, "1")
    window = MainWindow()
    try:
        apply_default_focused_shell(window)
        assert len(_visible_titles(window)) == window.navigation.count()
    finally:
        window.close()


def test_allow_list_titles_exist_in_main_window_navigation(qt_app) -> None:
    """A renamed navigation entry must not silently fall out of the allow-list."""
    from drilling_intelligence.ui.main_window import _NAVIGATION
    from drilling_intelligence.ui.scope import IN_SCOPE_NAVIGATION

    missing = [title for title in IN_SCOPE_NAVIGATION if title not in _NAVIGATION]
    assert not missing, f"allow-list entries missing from MainWindow navigation: {missing}"
