"""Offscreen tests for the focused Prog-Proc v1 navigation mode.

Phase 2 (PR #6 in the production-readiness audit) keeps every legacy page built
and importable, but the launcher's default shell may expose only the approved
Program/Procedure authoring surface. These tests exercise the real QMainWindow,
not a mocked navigation list.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.ui

_OUT_OF_SCOPE_LABELS = (
    "Overview",
    "Batch DDR Import",
    "DDR Candidates",
    "Survey Import",
    "Trajectory",
    "Mud Engineering",
    "Mud Program & Hydraulics",
    "Daily DDR",
    "Operations & NPT",
    "Engineering Modules",
    "Planning & Offsets",
    "Analytics",
    "Search",
    "AI Copilot",
    "Decision",
    "Comparison",
    "Report",
    "Sections",
    "Plan vs Actual",
    "Records",
    "Conflicts",
    "Relations",
    "Calculations",
)


def _release(qt_app) -> None:
    from drilling_intelligence.ui.lifetime import release_top_level_widgets

    release_top_level_widgets(qt_app)
    qt_app.processEvents()


def test_focused_mode_exposes_only_approved_prog_proc_labels(qt_app) -> None:
    from drilling_intelligence.ui.main_window import (
        _NAVIGATION,
        FOCUSED_NAVIGATION,
        FOCUSED_NAVIGATION_MODE,
        MainWindow,
    )

    window = MainWindow(navigation_mode=FOCUSED_NAVIGATION_MODE)
    try:
        labels = window.visible_navigation_labels()
        assert window.navigation_mode == FOCUSED_NAVIGATION_MODE
        assert labels == FOCUSED_NAVIGATION
        assert set(FOCUSED_NAVIGATION) <= set(_NAVIGATION)
        assert "Program Builder" in labels
        assert "Procedure Builder" in labels
        for hidden in _OUT_OF_SCOPE_LABELS:
            assert hidden in _NAVIGATION, hidden
            assert hidden not in labels, hidden
        # All pages are still constructed; only their navigation rows are hidden.
        assert window.pages.count() == len(_NAVIGATION)
    finally:
        _release(qt_app)


def test_focused_navigation_rows_map_to_the_real_stacked_pages(qt_app) -> None:
    from drilling_intelligence.ui.main_window import (
        _NAVIGATION,
        FOCUSED_NAVIGATION,
        FOCUSED_NAVIGATION_MODE,
        MainWindow,
    )

    window = MainWindow(navigation_mode=FOCUSED_NAVIGATION_MODE)
    try:
        for row, label in enumerate(FOCUSED_NAVIGATION):
            window.navigation.setCurrentRow(row)
            assert window.navigation.currentItem().text() == label
            assert window.pages.currentIndex() == _NAVIGATION.index(label)
            assert window.pages.currentWidget() is not None
    finally:
        _release(qt_app)


def test_full_mode_remains_the_direct_construction_default(qt_app) -> None:
    from drilling_intelligence.ui.main_window import (
        _NAVIGATION,
        FULL_NAVIGATION_MODE,
        MainWindow,
    )

    window = MainWindow()
    try:
        assert window.navigation_mode == FULL_NAVIGATION_MODE
        assert window.visible_navigation_labels() == _NAVIGATION
        # A legacy page stays reachable for the existing workbench tests.
        row = _NAVIGATION.index("Daily DDR")
        window.navigation.setCurrentRow(row)
        assert window.pages.currentIndex() == row
    finally:
        _release(qt_app)


def test_unknown_navigation_mode_is_refused_before_a_window_is_built(qt_app) -> None:
    from drilling_intelligence.ui.main_window import MainWindow

    with pytest.raises(ValueError, match="unknown navigation mode"):
        MainWindow(navigation_mode="legacy")
