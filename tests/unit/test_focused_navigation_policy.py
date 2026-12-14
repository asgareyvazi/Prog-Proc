"""Static policy tests for the focused Prog-Proc shell.

These read the source without importing Qt, so the launcher's Qt-free import
contract is not weakened by the Phase 2 navigation policy.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAIN_WINDOW = ROOT / "src" / "drilling_intelligence" / "ui" / "main_window.py"
APP = ROOT / "src" / "drilling_intelligence" / "ui" / "app.py"

_OUT_OF_SCOPE = frozenset(
    {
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
    }
)


def _string_tuple(source: Path, name: str) -> tuple[str, ...]:
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
            value = ast.literal_eval(node.value)
            assert isinstance(value, tuple)
            assert all(isinstance(item, str) for item in value)
            return value
    raise AssertionError(f"{name} not found in {source}")


def test_focused_labels_are_a_subset_of_the_full_navigation() -> None:
    full = _string_tuple(MAIN_WINDOW, "_NAVIGATION")
    focused = _string_tuple(MAIN_WINDOW, "FOCUSED_NAVIGATION")
    assert focused
    assert set(focused) <= set(full)
    assert len(focused) == len(set(focused))
    assert "Program Builder" in focused
    assert "Procedure Builder" in focused
    assert "Well Workspace" in focused
    assert "Template Library" in focused
    assert "Import & Export" in focused
    assert "Evidence" in focused


def test_focused_shell_does_not_expose_frozen_out_of_scope_pages() -> None:
    focused = set(_string_tuple(MAIN_WINDOW, "FOCUSED_NAVIGATION"))
    assert not (_OUT_OF_SCOPE & focused), sorted(_OUT_OF_SCOPE & focused)
    assert set(_string_tuple(MAIN_WINDOW, "_NAVIGATION")) >= _OUT_OF_SCOPE


def test_launcher_passes_the_focused_mode_to_main_window() -> None:
    tree = ast.parse(APP.read_text(encoding="utf-8"), filename=str(APP))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "MainWindow"
    ]
    assert len(calls) == 1
    keywords = {kw.arg: kw.value for kw in calls[0].keywords}
    assert "navigation_mode" in keywords
    assert isinstance(keywords["navigation_mode"], ast.Name)
    assert keywords["navigation_mode"].id == "FOCUSED_NAVIGATION_MODE"


def test_focused_mode_constant_is_stable() -> None:
    tree = ast.parse(MAIN_WINDOW.read_text(encoding="utf-8"), filename=str(MAIN_WINDOW))
    values: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and isinstance(node.value, ast.Constant):
                values[target.id] = node.value.value
    assert values["FOCUSED_NAVIGATION_MODE"] == "focused"
    assert values["FULL_NAVIGATION_MODE"] == "full"
    assert values["DEFAULT_NAVIGATION_MODE"] == "full"
