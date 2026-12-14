"""Unit tests for readable Program/Procedure authoring refusals.

These tests import no Qt module: the formatter is a presentation helper for the
Qt status label, but its contract must be verifiable in a headless lane.
"""

from __future__ import annotations

import ast
from pathlib import Path

from drilling_intelligence.core.errors import ValidationError, WorkspaceError
from drilling_intelligence.ui.authoring_errors import describe_authoring_error

ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "src" / "drilling_intelligence" / "ui" / "authoring_pages.py"
FORMATTER = ROOT / "src" / "drilling_intelligence" / "ui" / "authoring_errors.py"


def test_incomplete_program_checklist_is_readable_and_not_a_repr_dump() -> None:
    exc = ValidationError(
        "Program is incomplete for review submission",
        checklist={
            "record_type": "drilling_program",
            "missing": ["structured_sections", "planned_targets"],
            "unresolved_sections": ["section:design_basis"],
            "ready_for_review": False,
            "approval_is_not_implied": True,
        },
    )
    text = describe_authoring_error(exc)
    assert text.startswith("Error: Program is incomplete for review submission")
    assert "missing: structured_sections, planned_targets" in text
    assert "unresolved sections: section:design_basis" in text
    assert "checklist={" not in text
    assert "'ready_for_review'" not in text
    assert len(text) <= 360


def test_incomplete_procedure_lists_step_gaps_and_required_author_inputs() -> None:
    exc = ValidationError(
        "Procedure is incomplete for review submission",
        checklist={
            "missing": [],
            "incomplete_steps": [
                {
                    "sequence": 1,
                    "missing": ["instructions", "responsible_role"],
                    "author_inputs_required": [{"field": "instructions"}],
                },
                {"sequence": 2, "missing": ["acceptance_criteria"]},
            ],
            "required_author_inputs": [
                {"sequence": 1, "field": "instructions"},
                {"sequence": 2, "field": "acceptance_criteria"},
            ],
            "ready_for_review": False,
        },
    )
    text = describe_authoring_error(exc)
    assert "incomplete steps: step 1: instructions, responsible_role" in text
    assert "step 2: acceptance_criteria" in text
    assert "author input required: acceptance_criteria, instructions (2 prompt(s))" in text
    assert "checklist={" not in text


def test_stale_write_context_is_explicit_without_dumping_the_whole_dict() -> None:
    exc = ValidationError(
        "stale engineering revision; reload it before editing",
        expected_updated_at="2026-12-13T10:00:00+00:00",
        actual_updated_at="2026-12-13T10:01:00+00:00",
    )
    text = describe_authoring_error(exc)
    assert text.startswith("Error: stale engineering revision")
    assert "expected_updated_at: 2026-12-13T10:00:00+00:00" in text
    assert "actual_updated_at: 2026-12-13T10:01:00+00:00" in text


def test_hint_and_generic_exception_are_bounded() -> None:
    with_hint = describe_authoring_error(
        WorkspaceError("workspace is not writable", path="workspace/example")
    )
    assert "Error: workspace is not writable" in with_hint
    assert "path: workspace/example" in with_hint
    assert "Create or select a workspace directory" in with_hint

    generic = describe_authoring_error(RuntimeError("unexpected failure"))
    assert generic == "Error: unexpected failure"

    long_exc = ValidationError("x" * 900)
    text = describe_authoring_error(long_exc)
    assert text.startswith("Error: ")
    assert text.endswith("...")
    assert len(text) <= 360


def test_every_authoring_page_status_error_uses_the_formatter() -> None:
    source = PAGES.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(PAGES))
    assert "from .authoring_errors import describe_authoring_error" in source
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "describe_authoring_error"
    ]
    assert len(calls) >= 3
    assert FORMATTER.is_file()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            for value in node.values:
                assert not (
                    isinstance(value, ast.Constant)
                    and isinstance(value.value, str)
                    and value.value.startswith("Error:")
                ), "a raw 'Error: {exc}' status label bypasses the formatter"
