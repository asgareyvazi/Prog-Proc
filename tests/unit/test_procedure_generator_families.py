"""Phase 3 gates: generate-from-Program maps sections to controlled procedure families.

The generator must produce meaningful structured steps from mapped sections, explicit
author-input tasks for unmapped sections, keep the exact-revision link, and never
fabricate instruction text or parameters.
"""

from __future__ import annotations

from drilling_intelligence.engineering.authoring import EngineeringAuthoringService
from drilling_intelligence.engineering.templates import (
    PROCEDURE_FAMILIES,
    PROGRAM_SECTION_TO_PROCEDURE_FAMILY,
    create_from_template,
)
from drilling_intelligence.wells.repository import WellRepository


def _make_program(svc, well_id):
    return create_from_template(
        svc,
        "program",
        "professional_drilling_program_17",
        content={"title": "P", "code": "P-1", "author": "a", "well_id": well_id},
    )


def test_generator_uses_controlled_families_for_mapped_sections(workspace) -> None:
    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well(name="GEN-1")
        wid = well.id
        svc = EngineeringAuthoringService(session)
        prog = _make_program(svc, wid)
        proc = svc.generate_procedure_from_program(
            prog.id, title="Proc", code="PR-1", created_by="a"
        )
        steps = svc.repository.list_procedure_steps(proc.id)
        titles = [s.title for s in steps]
        # mapped sections produce family steps with family identity in the title
        assert any("casing_running" in t for t in titles)
        assert any("well_control_response" in t for t in titles)
        assert any("survey_mwd" in t for t in titles)
        # every family step carries provenance to the exact program section + family version
        for s in steps:
            if "AUTHOR INPUT REQUIRED" not in s.title:
                prov = s.provenance[-1]
                assert prov["program_revision_id"] == prog.id
                assert prov["procedure_family"] in PROCEDURE_FAMILIES
                assert (
                    prov["procedure_family_version"]
                    == PROCEDURE_FAMILIES[prov["procedure_family"]]["version"]
                )


def test_unmapped_sections_become_explicit_missing_input_tasks(workspace) -> None:
    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well(name="GEN-2")
        svc = EngineeringAuthoringService(session)
        prog = _make_program(svc, well.id)
        proc = svc.generate_procedure_from_program(
            prog.id, title="Proc", code="PR-2", created_by="a"
        )
        steps = svc.repository.list_procedure_steps(proc.id)
        tasks = [s for s in steps if "AUTHOR INPUT REQUIRED" in s.title]
        # 17 sections, 9 mapped -> 8 explicit missing-input tasks
        assert len(tasks) == 17 - len(PROGRAM_SECTION_TO_PROCEDURE_FAMILY)
        for t in tasks:
            assert t.provenance[-1]["event"] == "generated_missing_input_task"
            assert "missing" in t.provenance[-1]


def test_generator_never_fabricates_content_and_blocks_readiness(workspace) -> None:
    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well(name="GEN-3")
        svc = EngineeringAuthoringService(session)
        prog = _make_program(svc, well.id)
        proc = svc.generate_procedure_from_program(
            prog.id, title="Proc", code="PR-3", created_by="a"
        )
        steps = svc.repository.list_procedure_steps(proc.id)
        # no invented instructions or parameters: every step keeps the placeholder and
        # has an empty parameter list
        assert all(s.instructions.startswith("PLACEHOLDER") for s in steps)
        assert all(not s.parameters for s in steps)
        # exact-revision link, never auto-relinked
        link = svc.procedure_program_link(proc.id)
        assert link["link_status"] == "LINKED"
        assert link["program_revision_id"] == prog.id
        # approval is blocked while required technical information is missing
        validation = svc.validate_procedure(proc.id)
        assert validation["ready_for_review"] is False
        assert validation["incomplete_steps"]
