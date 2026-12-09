"""Offscreen contracts for the Phase 3 Program Builder guard."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from drilling_intelligence.engineering.program_readiness import evaluate_sections

pytestmark = pytest.mark.ui


@pytest.fixture(autouse=True)
def _isolate_guard(qt_app):
    """The guard patches ProgramBuilderPage at class level; never let it leak to other modules."""
    from drilling_intelligence.ui.program_guard import uninstall_program_guard

    uninstall_program_guard()
    yield
    uninstall_program_guard()


def _blocked():
    return evaluate_sections(
        [
            SimpleNamespace(sequence=1, section_key="a", title="Well Data", completion_state="SOURCE_PROVIDED"),
            SimpleNamespace(sequence=2, section_key="b", title="Casing Design", completion_state="OWNER_DECISION_REQUIRED"),
        ],
        program_id="prog-1",
    )


def _ready():
    return evaluate_sections(
        [SimpleNamespace(sequence=1, section_key="a", title="Well Data", completion_state="SOURCE_PROVIDED")],
        program_id="prog-1",
    )


def _page():
    from drilling_intelligence.ui.authoring_pages import ProgramBuilderPage
    from drilling_intelligence.ui.program_guard import install_program_guard

    install_program_guard()
    return ProgramBuilderPage(lambda: None)


def test_install_is_idempotent_and_reversible() -> None:
    from drilling_intelligence.ui.authoring_pages import ProgramBuilderPage
    from drilling_intelligence.ui.program_guard import (
        install_program_guard,
        uninstall_program_guard,
    )

    original = ProgramBuilderPage._do_decide
    install_program_guard()
    patched = ProgramBuilderPage._do_decide
    assert patched is not original
    install_program_guard()
    assert ProgramBuilderPage._do_decide is patched
    uninstall_program_guard()
    assert ProgramBuilderPage._do_decide is original


def test_page_has_persistent_revision_header() -> None:
    page = _page()
    try:
        assert page.revision_header.objectName() == "programRevisionHeader"
        assert page.revision_header.text() == "No Program revision open."
    finally:
        page.close()


def test_approval_is_refused_with_exact_blocking_list(monkeypatch) -> None:
    from drilling_intelligence.ui import program_guard

    page = _page()
    calls: list[object] = []
    try:
        page._program_id = "prog-1"
        monkeypatch.setattr(program_guard, "_readiness_for", lambda _page: _blocked())
        monkeypatch.setattr(page, "_lifecycle_call", lambda *a, **k: calls.append(a) or True)
        page._do_decide(True)
        assert calls == [], "a blocked revision must never reach the approval service call"
        text = page.status_label.text()
        assert text.startswith("Approval refused")
        assert "2. Casing Design [OWNER_DECISION_REQUIRED]" in text
    finally:
        page.close()


def test_ready_revision_reaches_the_service_call(monkeypatch) -> None:
    from drilling_intelligence.ui import program_guard

    page = _page()
    calls: list[object] = []
    try:
        page._program_id = "prog-1"
        monkeypatch.setattr(program_guard, "_readiness_for", lambda _page: _ready())
        monkeypatch.setattr(page, "_lifecycle_call", lambda *a, **k: calls.append(a) or False)
        page._do_decide(True)
        assert len(calls) == 1
    finally:
        page.close()


def test_rejection_is_never_blocked(monkeypatch) -> None:
    from drilling_intelligence.ui import program_guard

    page = _page()
    calls: list[object] = []
    try:
        page._program_id = "prog-1"
        monkeypatch.setattr(program_guard, "_readiness_for", lambda _page: _blocked())
        monkeypatch.setattr(page, "_lifecycle_call", lambda *a, **k: calls.append(a) or False)
        page._do_decide(False)
        assert len(calls) == 1
    finally:
        page.close()


def test_header_text_shows_revision_status_and_blocking() -> None:
    from drilling_intelligence.ui.program_guard import render_header_text

    record = SimpleNamespace(
        code="W-17-DRP", title="Well 17 Program", revision=2, status="DRAFT",
        is_current=True, created_by="a.engineer",
    )
    text = render_header_text(record, _blocked())
    assert "W-17-DRP | Well 17 Program | rev 2 | DRAFT | current" in text
    assert "author: a.engineer" in text
    assert "Casing Design [OWNER_DECISION_REQUIRED]" in text
