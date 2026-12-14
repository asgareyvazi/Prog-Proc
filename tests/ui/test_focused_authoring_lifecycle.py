"""Focused-shell Program/Procedure lifecycle smoke tests (Phase 3 / B-004).

These tests drive the real ``MainWindow(navigation_mode="focused")`` and its
write-capable authoring pages, not a mocked navigation list and not a service-only
shortcut.  They cover the operator path: create from a DRAFT, see a readable
refusal for an incomplete submission, complete the structured content, submit,
review with a distinct declared reviewer, approve, refuse edits outside DRAFT,
revise without inherited approval, compare, export, and link a Procedure to one
exact Program revision.

Actor strings are declared attribution, not authentication.  A green offscreen
Qt run is not physical Windows acceptance and does not imply technical approval
or field-use qualification.
"""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.ui


def _release(qt_app) -> None:
    from drilling_intelligence.ui.lifetime import release_top_level_widgets

    release_top_level_widgets(qt_app)
    qt_app.processEvents()


def _open_focused_window(controller, workspace):
    from drilling_intelligence.ui.main_window import FOCUSED_NAVIGATION_MODE, MainWindow

    assert controller.open_workspace(workspace.root, config_path=workspace.settings.source_path)
    return MainWindow(controller, navigation_mode=FOCUSED_NAVIGATION_MODE)


def _select_focused_page(window, label: str) -> None:
    from drilling_intelligence.ui.main_window import _NAVIGATION

    matches = [
        row
        for row in range(window.navigation.count())
        if window.navigation.item(row).text() == label
    ]
    assert len(matches) == 1
    window.navigation.setCurrentRow(matches[0])
    # Focused rows keep the real stacked-page index in UserRole.
    assert window.pages.currentIndex() == _NAVIGATION.index(label)


def _make_well(workspace, code: str) -> str:
    from drilling_intelligence.wells.repository import WellRepository

    with workspace.database.unit_of_work() as session:
        wells = WellRepository(session)
        project = wells.get_or_create_project("Focused Phase 3 Block")
        return wells.create_well(code, project_id=project.id).id


def test_focused_program_builder_refusals_and_complete_lifecycle(
    qt_app, workspace, tmp_path
) -> None:
    from drilling_intelligence.core.errors import ValidationError
    from drilling_intelligence.engineering.authoring import EngineeringAuthoringService
    from drilling_intelligence.engineering.export import export_record
    from drilling_intelligence.engineering.repository import EngineeringRepository
    from drilling_intelligence.ui.authoring_errors import describe_authoring_error
    from drilling_intelligence.ui.controller import ReviewController
    from drilling_intelligence.ui.main_window import FOCUSED_NAVIGATION

    well_id = _make_well(workspace, "FP-01")
    controller = ReviewController()
    window = _open_focused_window(controller, workspace)
    try:
        assert window.visible_navigation_labels() == FOCUSED_NAVIGATION
        assert "Program Builder" in FOCUSED_NAVIGATION
        assert "Daily DDR" not in FOCUSED_NAVIGATION
        _select_focused_page(window, "Program Builder")
        page = window.program_builder_page
        assert window.pages.currentWidget() is page

        page.title_input.setText("Focused lifecycle program")
        page.code_input.setText("FP-DRP-1")
        page.author_input.setText("author-fp")
        page.well_input.setText(well_id)
        page.template_combo.setCurrentIndex(0)  # blank; content added below
        page.create_button.click()
        program_id = page._program_id
        assert program_id is not None
        assert "rev 1" in page.status_label.text()

        # Incomplete submission must produce a readable checklist, not a repr dump.
        page.submit_button.click()
        refusal = page.status_label.text()
        assert refusal.startswith("Error: Program is incomplete for review submission")
        assert "missing: structured_sections, planned_targets" in refusal
        assert "checklist={" not in refusal

        page.section_add_button.click()
        page.section_list.setCurrentRow(0)
        page.section_title_input.setText("Design basis")
        page.section_key_input.setText("design_basis")
        page.section_state_combo.setCurrentText("SOURCE_PROVIDED")
        page.section_source_input.setText("FP-SRC-1")
        page.section_content_input.setPlainText("Focused-shell fixture basis text.")
        page.section_save_button.click()
        assert "Section saved" in page.status_label.text()

        page.target_add_button.click()
        page.target_list.setCurrentRow(0)
        page.target_name_input.setText("12 1/4 in")
        page.target_hole_input.setText("12.25")
        page.target_depth_value_input.setText("1800")
        page.target_depth_unit_input.setText("m")
        page.target_section_key_input.setText("design_basis")
        page.target_source_input.setText("FP-SRC-1")
        page.target_save_button.click()
        assert "Target saved" in page.status_label.text()

        page.validate_button.click()
        assert "ready_for_review=True" in page.status_label.text()

        # A concurrent editor advances the freshness token; a stale token is refused.
        with workspace.database.read_only() as session:
            repo = EngineeringRepository(session)
            stale_token = EngineeringAuthoringService._token(repo.get_program(program_id))
        with workspace.database.unit_of_work() as session:
            repo = EngineeringRepository(session)
            service = EngineeringAuthoringService(session)
            row = repo.get_program(program_id)
            service.update_record_content(
                "program",
                program_id,
                expected_updated_at=service._token(row),
                changes={"summary": "concurrent editor change"},
            )
        with workspace.database.unit_of_work() as session:
            service = EngineeringAuthoringService(session)
            with pytest.raises(ValidationError) as caught:
                service.submit(
                    "program", program_id, expected_updated_at=stale_token, by="author-fp"
                )
        stale_text = describe_authoring_error(caught.value)
        assert "stale engineering revision" in stale_text
        assert "actual_updated_at" in stale_text

        # The UI always re-reads the current token, so the real operator can submit.
        page.submit_button.click()
        assert "Submitted" in page.status_label.text()

        page.note_input.setText("self-review must be refused")
        page.review_button.click()
        self_review = page.status_label.text()
        assert self_review.startswith("Error:")
        assert "cannot also be its reviewer" in self_review

        page.author_input.setText("reviewer-fp")
        page.note_input.setText("structural checklist independently reviewed")
        page.review_button.click()
        assert "Review recorded" in page.status_label.text()
        page.note_input.setText("approved exact revision 1")
        page.approve_button.click()
        assert "APPROVED" in page.status_label.text()

        with workspace.database.read_only() as session:
            approved = EngineeringRepository(session).get_program(program_id)
            assert str(approved.status) == "APPROVED"
            assert approved.reviewer == "reviewer-fp"

        # An approved, exact revision is immutable: editing a section is refused.
        page.section_list.setCurrentRow(0)
        page.section_title_input.setText("edit after approval")
        page.section_save_button.click()
        after_approval = page.status_label.text()
        assert after_approval.startswith("Error:")
        assert "current DRAFT" in after_approval

        page.author_input.setText("author-fp")
        page.revise_button.click()
        assert "DRAFT revision created" in page.status_label.text()
        with workspace.database.read_only() as session:
            repo = EngineeringRepository(session)
            revised = repo.get_program(page._program_id)
            assert revised.revision == 2
            assert str(revised.status) == "DRAFT"
            assert revised.approved_at is None
            old = repo.get_program(program_id)
            assert old.is_current is False
            assert old.approved_at is not None

        page.compare_button.click()
        assert "Comparison" in page.status_label.text()

        out = tmp_path / "focused-program.json"
        with workspace.database.unit_of_work() as session:
            service = EngineeringAuthoringService(session)
            result = export_record(service, "program", page._program_id, fmt="json", out_path=out)
        assert result["watermarked_draft"] is True
        payload = json.loads(out.read_text(encoding="utf-8"))
        assert payload["title"] == "Focused lifecycle program"
        assert payload["revision"] == 2
        assert len(payload["sections"]) == 1
    finally:
        _release(qt_app)


def test_focused_procedure_purpose_editor_and_exact_revision_lifecycle(qt_app, workspace) -> None:
    from drilling_intelligence.engineering.authoring import EngineeringAuthoringService
    from drilling_intelligence.engineering.repository import EngineeringRepository
    from drilling_intelligence.ui.controller import ReviewController

    well_id = _make_well(workspace, "FP-02")
    with workspace.database.unit_of_work() as session:
        program = EngineeringRepository(session).create_program(
            code="FP-LINK-DRP",
            title="Focused link target",
            author="author-fp",
            created_by="author-fp",
            well_id=well_id,
        )
        program_id = program.id

    controller = ReviewController()
    window = _open_focused_window(controller, workspace)
    try:
        _select_focused_page(window, "Procedure Builder")
        page = window.procedure_builder_page
        assert window.pages.currentWidget() is page

        page.title_input.setText("Focused lifecycle procedure")
        page.code_input.setText("FP-PROC-1")
        page.author_input.setText("author-fp")
        page.well_input.setText(well_id)
        page.template_combo.setCurrentIndex(0)  # blank; purpose and step added via UI
        page.create_button.click()
        procedure_id = page._program_id
        assert procedure_id is not None
        assert page.purpose_input.toPlainText() == ""

        page.submit_button.click()
        incomplete = page.status_label.text()
        assert incomplete.startswith("Error: Procedure is incomplete for review submission")
        assert "purpose_and_scope" in incomplete
        assert "structured_steps" in incomplete
        assert "checklist={" not in incomplete

        # The Phase 3 purpose/scope editor closes a service-only workflow gap.
        page.purpose_input.setPlainText("Focused-shell fixture purpose and scope.")
        page.save_purpose_button.click()
        assert "Purpose & scope saved" in page.status_label.text()
        with workspace.database.read_only() as session:
            saved = EngineeringRepository(session).get_procedure(procedure_id)
            assert saved.description == "Focused-shell fixture purpose and scope."

        page.step_add_button.click()
        page.step_list.setCurrentRow(0)
        page.step_title_input.setText("Notify driller")
        page.step_instructions_input.setPlainText("Fixture controlled instruction text.")
        page.step_role_input.setText("driller")
        page.step_acceptance_input.setPlainText("Acknowledged in the daily log.")
        page.step_state_combo.setCurrentText("SOURCE_PROVIDED")
        page.step_source_input.setText("FP-SRC-1")
        page.step_save_button.click()
        assert "Step saved" in page.status_label.text()

        page.validate_button.click()
        assert "ready_for_review=True" in page.status_label.text()

        page._reload_programs()
        page.program_combo.setCurrentIndex(0)
        page.link_button.click()
        assert page.link_status_label.text() == "LINKED"
        with workspace.database.read_only() as session:
            service = EngineeringAuthoringService(session)
            assert service.procedure_program_link(procedure_id)["link_status"] == "LINKED"

        page.submit_button.click()
        assert "Submitted" in page.status_label.text()
        page.author_input.setText("reviewer-fp")
        page.note_input.setText("independent structural review")
        page.review_button.click()
        assert "Review recorded" in page.status_label.text()
        page.note_input.setText("approved exact procedure revision 1")
        page.approve_button.click()
        assert "APPROVED" in page.status_label.text()

        with workspace.database.read_only() as session:
            repo = EngineeringRepository(session)
            approved = repo.get_procedure(procedure_id)
            assert str(approved.status) == "APPROVED"
            assert approved.reviewer == "reviewer-fp"
            assert approved.program_revision_id == program_id
            assert approved.description == "Focused-shell fixture purpose and scope."

        # DRAFT-only rule also applies to the new record-level editor.
        page.purpose_input.setPlainText("Attempted edit after approval.")
        page.save_purpose_button.click()
        after_approval = page.status_label.text()
        assert after_approval.startswith("Error:")
        assert "current DRAFT" in after_approval
    finally:
        _release(qt_app)
