"""Program-to-Procedure mapping must preserve source and fail closed on missing inputs."""

from __future__ import annotations

import pytest

from drilling_intelligence.engineering.authoring import EngineeringAuthoringService
from drilling_intelligence.engineering.templates import (
    PROCEDURE_FAMILIES,
    PROGRAM_SECTION_PROCEDURE_DISPOSITION,
    PROGRAM_SECTION_TO_PROCEDURE_FAMILY,
    PROGRAM_TEMPLATES,
    create_from_template,
)
from drilling_intelligence.wells.repository import WellRepository

_ALLOWED_DISPOSITIONS = {"PROCEDURE_FAMILY", "SOURCE_REFERENCES", "NON_OPERATIONAL"}


def _make_program(service, well_id):
    return create_from_template(
        service,
        "program",
        "professional_drilling_program_17",
        content={"title": "P", "code": "P-1", "author": "a", "well_id": well_id},
    )


def _generated(service, program):
    return service.generate_procedure_from_program(
        program.id, title="Procedure", code="PR-1", created_by="a"
    )


def test_every_canonical_program_section_has_an_explicit_disposition() -> None:
    template_keys = {
        key for key, _title in PROGRAM_TEMPLATES["professional_drilling_program_17"]["sections"]
    }
    assert set(PROGRAM_SECTION_PROCEDURE_DISPOSITION) == template_keys
    assert set(PROGRAM_SECTION_TO_PROCEDURE_FAMILY) == {
        key
        for key, item in PROGRAM_SECTION_PROCEDURE_DISPOSITION.items()
        if item["disposition"] == "PROCEDURE_FAMILY"
    }
    assert all(
        item["disposition"] in _ALLOWED_DISPOSITIONS
        for item in PROGRAM_SECTION_PROCEDURE_DISPOSITION.values()
    )
    assert all(
        item.get("family") in PROCEDURE_FAMILIES
        for item in PROGRAM_SECTION_PROCEDURE_DISPOSITION.values()
        if item["disposition"] == "PROCEDURE_FAMILY"
    )


def test_sparse_program_mapping_shows_all_missing_canonical_sections(workspace) -> None:
    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well(name="GEN-SPARSE")
        service = EngineeringAuthoringService(session)
        program = service.repository.create_program(
            code="P-SPARSE", title="Sparse", author="a", well_id=well.id
        )
        procedure = _generated(service, program)
        assert procedure.title == "Procedure"
        assert procedure.code == "PR-1"
        assert procedure.well_id == well.id
        assert procedure.created_by == "a"
        assert procedure.procedure_type == "program_derived"
        assert procedure.attributes["source_program_revision_id"] == program.id
        generated = next(
            item for item in procedure.provenance if item.get("event") == "generated_from_program"
        )
        mappings = generated["mapping"]
        assert len(mappings) == 17
        assert {item["section_key"] for item in mappings} == set(
            PROGRAM_SECTION_PROCEDURE_DISPOSITION
        )
        assert all(item["completion_state"] == "MISSING" for item in mappings)
        assert all(item["is_present"] is False for item in mappings)
        assert all(item["program_section_id"] is None for item in mappings)
        assert service.repository.list_procedure_steps(procedure.id) == []


def test_generation_retains_all_section_mapping_and_only_makes_operational_steps(workspace) -> None:
    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well(name="GEN-1")
        service = EngineeringAuthoringService(session)
        program = _make_program(service, well.id)
        procedure = _generated(service, program)
        assert procedure.title == "Procedure"
        assert procedure.code == "PR-1"
        assert procedure.well_id == well.id
        assert procedure.created_by == "a"
        assert procedure.procedure_type == "multi_family"
        assert procedure.attributes["source_program_revision_id"] == program.id
        assert set(procedure.attributes["procedure_family_versions"]) == {
            item["family"]
            for item in PROGRAM_SECTION_PROCEDURE_DISPOSITION.values()
            if item.get("family")
        }
        steps = service.repository.list_procedure_steps(procedure.id)

        generated = next(
            item for item in procedure.provenance if item.get("event") == "generated_from_program"
        )
        mappings = generated["mapping"]
        assert len(mappings) == 17
        assert {item["section_key"] for item in mappings} == set(
            PROGRAM_SECTION_PROCEDURE_DISPOSITION
        )
        assert all(item["disposition"] in _ALLOWED_DISPOSITIONS for item in mappings)
        assert all("program_section_id" in item and "reason" in item for item in mappings)

        assert any("casing_running" in step.title for step in steps)
        assert any("well_control_response" in step.title for step in steps)
        assert any("survey_mwd" in step.title for step in steps)
        assert all(step.completion_state == "OWNER_DECISION_REQUIRED" for step in steps)
        assert all(step.instructions.startswith("AUTHOR INPUT REQUIRED") for step in steps)
        assert all("PLACEHOLDER" not in step.instructions for step in steps)
        for step in steps:
            source = step.provenance[-1]
            assert source["program_revision_id"] == program.id
            assert source["procedure_family"] in PROCEDURE_FAMILIES
            assert (
                source["procedure_family_version"]
                == PROCEDURE_FAMILIES[source["procedure_family"]]["version"]
            )

        # Non-operational and source-reference sections are mapped, not turned into generic steps.
        assert not any("time_cost" in step.title for step in steps)
        assert service.procedure_program_link(procedure.id)["program_revision_id"] == program.id


def test_exactly_associated_program_values_are_carried_with_units_and_provenance(workspace) -> None:
    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well(name="GEN-2")
        service = EngineeringAuthoringService(session)
        program = _make_program(service, well.id)
        sections = service.repository.list_program_sections(program.id)
        mud_section = next(section for section in sections if section.section_key == "e_mud")
        token = service._token(program)
        service.update_program_section(
            program.id,
            mud_section.id,
            expected_updated_at=token,
            changes={
                "content": "Synthetic planned mud density basis: source document DR-17.",
                "source_reference": "DR-17, section 4.2",
                "completion_state": "SOURCE_PROVIDED",
            },
        )
        program = service.repository.get_program(program.id)
        service.add_program_target(
            program.id,
            expected_updated_at=service._token(program),
            name="Mud plan target",
            planned_mud_weight_value=12.4,
            planned_mud_weight_unit="ppg",
            attributes={"program_section_key": "e_mud"},
            provenance=[
                {
                    "source_reference": "DR-17, table 4",
                    "document_id": "doc-mud-17",
                    "document_version_id": "ver-mud-17-r2",
                    "sha256": "0123456789abcdef",
                    "locator": {"table": 4, "row": 8},
                },
                {
                    "source_reference": "MUD-LAB-03, test 6",
                    "source_id": "lab-record-03",
                    "source_version": "rev-6",
                    "locator": {"page": 2, "table": 1},
                },
            ],
        )
        procedure = _generated(service, program)
        steps = [
            step
            for step in service.repository.list_procedure_steps(procedure.id)
            if "mud_preparation_treatment" in step.title
        ]
        assert steps
        generated = next(
            item for item in procedure.provenance if item.get("event") == "generated_from_program"
        )
        mud_mapping = next(item for item in generated["mapping"] if item["section_key"] == "e_mud")
        assert (
            mud_mapping["content"] == "Synthetic planned mud density basis: source document DR-17."
        )
        assert mud_mapping["source_reference"] == "DR-17, section 4.2"
        [target_context] = mud_mapping["family_target_context"]
        assert target_context["values"] == [
            {
                "field": "planned_mud_weight_value",
                "value": 12.4,
                "unit": "ppg",
                "source_references": target_context["source_references"],
            }
        ]
        assert [source["source_reference"] for source in target_context["source_references"]] == [
            "DR-17, table 4",
            "MUD-LAB-03, test 6",
        ]
        assert target_context["source_references"][0]["document_version_id"] == "ver-mud-17-r2"
        assert target_context["source_references"][0]["sha256"] == "0123456789abcdef"
        assert target_context["source_references"][1]["source_version"] == "rev-6"
        assert target_context["applicability"] == "SECTION_OR_FAMILY_CONTEXT_NOT_ASSIGNED_TO_STEPS"
        for step in steps:
            params = step.parameters
            assert not any(p["name"] == "planned_mud_weight_value" for p in params)
            assert not any(p["name"] == "program_section_context" for p in params)
            assert all(p["name"].startswith("author_input_required:") for p in params)
            assert any(
                p["name"] == "author_input_required:instructions"
                and p["value"]["expected_input"] == "approved instruction text"
                for p in params
            )
            assert any(p["name"] == "author_input_required:completion_state" for p in params)
        validation = service.validate_procedure(procedure.id)
        assert validation["ready_for_review"] is False
        assert any(
            item["field"] == "completion_state" for item in validation["required_author_inputs"]
        )


def test_target_section_association_must_be_exact_and_unambiguous(workspace) -> None:
    from drilling_intelligence.core.errors import ValidationError

    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well(name="GEN-4")
        service = EngineeringAuthoringService(session)
        program = _make_program(service, well.id)
        with pytest.raises(ValidationError, match="identify exactly one"):
            service.add_program_target(
                program.id,
                expected_updated_at=service._token(program),
                name="Bad mapping",
                attributes={"program_section_key": "not_a_program_section"},
            )
        mud = next(
            section
            for section in service.repository.list_program_sections(program.id)
            if section.section_key == "e_mud"
        )
        with pytest.raises(ValidationError, match="different Program sections"):
            service.add_program_target(
                program.id,
                expected_updated_at=service._token(program),
                name="Conflicting mapping",
                attributes={
                    "program_section_id": mud.id,
                    "program_section_key": "d_hole_casing",
                },
            )
        target = service.add_program_target(
            program.id,
            expected_updated_at=service._token(program),
            name="Legacy conflicting mapping",
            planned_mud_weight_value=12.0,
            planned_mud_weight_unit="ppg",
            attributes={"program_section_id": mud.id},
        )
        target.attributes = {
            "program_section_id": mud.id,
            "program_section_key": "d_hole_casing",
        }
        procedure = _generated(service, program)
        generated = next(
            item for item in procedure.provenance if item.get("event") == "generated_from_program"
        )
        assert any(
            item["program_target_id"] == target.id
            and "identify different sections" in item["reason"]
            for item in generated["unmapped_program_targets"]
        )
        assert all(
            target.id not in item["explicitly_associated_target_ids"]
            for item in generated["mapping"]
        )


def test_target_values_are_not_guessed_into_a_procedure(workspace) -> None:
    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well(name="GEN-3")
        service = EngineeringAuthoringService(session)
        program = _make_program(service, well.id)
        service.add_program_target(
            program.id,
            expected_updated_at=service._token(program),
            name="Unassociated target",
            planned_depth_md_value=2400,
            planned_depth_md_unit="m",
        )
        program = service.repository.get_program(program.id)
        procedure = _generated(service, program)
        generated = next(
            item for item in procedure.provenance if item.get("event") == "generated_from_program"
        )
        assert generated["unmapped_program_targets"][0]["reason"].startswith(
            "No exact attributes.program_section_id"
        )
        steps = service.repository.list_procedure_steps(procedure.id)
        assert all(
            not any(
                parameter.get("name") == "planned_depth_md_value"
                for parameter in step.parameters or []
            )
            for step in steps
        )
