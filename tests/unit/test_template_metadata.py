"""B-005 / PR #9 bounded slice: professional, versioned template metadata.

These tests are headless and database-free. They verify that the v2 Program and Procedure
templates add explicit placeholders, controlled-source requirements, approval blocks and
export layout metadata while preserving the no-fake-values rule and immutable old versions.
"""

from __future__ import annotations

from drilling_intelligence.engineering.templates import (
    PROCEDURE_TEMPLATES,
    PROGRAM_SECTION_PROCEDURE_DISPOSITION,
    PROGRAM_TEMPLATES,
    describe_template_version,
    format_template_version_summary,
    list_templates,
    resolve_template_version,
    template_definition_hash,
)

PROGRAM_V1 = "professional_drilling_program_17"
PROGRAM_V2 = "professional_drilling_program_17_v2"
PROCEDURE_V1 = "standard_operational_procedure"
PROCEDURE_V2 = "standard_operational_procedure_v2"


def test_professional_program_v2_keeps_canonical_section_disposition_keys() -> None:
    v1 = PROGRAM_TEMPLATES[PROGRAM_V1]
    v2 = PROGRAM_TEMPLATES[PROGRAM_V2]
    assert [key for key, _title in v2["sections"]] == [key for key, _title in v1["sections"]]
    assert [key for key, _title in v2["sections"]] == list(PROGRAM_SECTION_PROCEDURE_DISPOSITION)
    assert len(v2["sections"]) == 17


def test_professional_program_v2_records_explicit_requirements_without_content() -> None:
    spec = PROGRAM_TEMPLATES[PROGRAM_V2]
    metadata = spec["section_metadata"]
    assert set(metadata) == {key for key, _title in spec["sections"]}
    for key, requirement in metadata.items():
        assert "AUTHOR INPUT REQUIRED" in requirement["placeholder"], key
        assert requirement["approval_required"] is True, key
        assert requirement["source_requirements"], key
        assert all(
            "CONTROLLED SOURCE REQUIRED" in item for item in requirement["source_requirements"]
        ), key
        assert "engineering_value" not in requirement
        assert "unit" not in requirement
        assert "depth" not in requirement
    assert spec["export_layout"]["no_inferred_engineering_values"] is True
    assert spec["export_layout"]["draft_watermark_until_approved"] is True
    assert len(spec["approval_blocks"]) == 3
    assert all(
        "OWNER DECISION REQUIRED" in b["requirement"] or "AUTHOR INPUT REQUIRED" in b["requirement"]
        for b in spec["approval_blocks"]
    )
    assert "NO INFERRED VALUES" in " ".join(spec["source_requirements"])


def test_operational_procedure_v2_steps_remain_structure_only() -> None:
    v1 = PROCEDURE_TEMPLATES[PROCEDURE_V1]
    v2 = PROCEDURE_TEMPLATES[PROCEDURE_V2]
    assert [step["title"] for step in v2["steps"]] == [step["title"] for step in v1["steps"]]
    assert len(v2["steps"]) == 8
    for step in v2["steps"]:
        assert isinstance(step["hold_point"], bool)
        assert "PLACEHOLDER" in step["instructions_placeholder"]
        assert "AUTHOR INPUT REQUIRED" in step["instructions_placeholder"]
        assert step["source_requirements"]
        assert "CONTROLLED SOURCE REQUIRED" in step["source_requirements"][0]
        assert "AUTHOR INPUT REQUIRED" in step["records_required"]
        for forbidden in (
            "responsible_role",
            "acceptance_criteria",
            "parameters",
            "expected_result",
            "safety_controls",
        ):
            assert forbidden not in step
    assert v2["export_layout"]["no_inferred_operating_instructions"] is True
    assert v2["export_layout"]["draft_watermark_until_approved"] is True


def test_new_template_versions_are_current_and_old_versions_stay_readable() -> None:
    program_current = resolve_template_version("professional_drilling_program")
    program_old = resolve_template_version("professional_drilling_program", 1)
    procedure_current = resolve_template_version("operational_procedure")
    procedure_old = resolve_template_version("operational_procedure", 1)
    assert program_current["version"] == 2
    assert program_current["status"] == "CURRENT"
    assert program_current["template"] == PROGRAM_V2
    assert program_old["status"] == "SUPERSEDED"
    assert program_old["superseded"] is True
    assert program_old["template"] == PROGRAM_V1
    assert procedure_current["version"] == 2
    assert procedure_current["template"] == PROCEDURE_V2
    assert procedure_old["status"] == "SUPERSEDED"
    assert procedure_old["template"] == PROCEDURE_V1
    assert template_definition_hash(PROGRAM_TEMPLATES[PROGRAM_V1]) != template_definition_hash(
        PROGRAM_TEMPLATES[PROGRAM_V2]
    )
    assert template_definition_hash(PROCEDURE_TEMPLATES[PROCEDURE_V1]) != template_definition_hash(
        PROCEDURE_TEMPLATES[PROCEDURE_V2]
    )


def test_describe_template_version_returns_bounded_deep_copy() -> None:
    described = describe_template_version("professional_drilling_program", 2)
    assert described["template"] == PROGRAM_V2
    assert described["status"] == "CURRENT"
    assert described["immutable"] is True
    assert len(described["definition_hash"]) == 64
    assert described["metadata"]["section_count"] == 17
    assert described["metadata"]["section_requirement_count"] == 17
    assert described["metadata"]["step_count"] == 0
    assert described["metadata"]["metadata_version"] == 2
    described["spec"]["sections"][0] = "MUTATED"
    assert PROGRAM_TEMPLATES[PROGRAM_V2]["sections"][0][0] == "a_cover"

    procedure = describe_template_version("operational_procedure", 2)
    assert procedure["metadata"]["section_count"] == 0
    assert procedure["metadata"]["step_count"] == 8
    assert procedure["metadata"]["step_requirement_count"] == 8


def test_format_template_version_summary_is_readable_and_honest() -> None:
    v2 = format_template_version_summary("professional_drilling_program", 2)
    assert PROGRAM_V2 in v2
    assert "Definition SHA-256:" in v2
    assert "Placeholder policy:" in v2
    assert "Source requirements:" in v2
    assert "Approval blocks:" in v2
    assert "Export layout:" in v2
    assert "NO INFERRED VALUES" in v2
    assert "Sections: 17; section requirements: 17" in v2

    v1 = format_template_version_summary("professional_drilling_program", 1)
    assert PROGRAM_V1 in v1
    assert "SUPERSEDED" in v1
    assert "(not recorded for this version)" in v1
    assert "Metadata version: 1" in v1


def test_list_templates_exposes_v2_metadata_to_cli_and_ui() -> None:
    programs = list_templates("programs")
    procedures = list_templates("procedures")
    assert PROGRAM_V2 in programs
    assert PROCEDURE_V2 in procedures
    assert programs[PROGRAM_V2]["metadata_version"] == 2
    assert programs[PROGRAM_V2]["export_layout"]["no_inferred_engineering_values"] is True
    assert len(programs[PROGRAM_V2]["section_metadata"]) == 17
    assert procedures[PROCEDURE_V2]["metadata_version"] == 2
    assert procedures[PROCEDURE_V2]["export_layout"]["no_inferred_operating_instructions"] is True
    assert len(procedures[PROCEDURE_V2]["steps"]) == 8
    # Old versions remain listed and are not retroactively enriched.
    assert "export_layout" not in programs[PROGRAM_V1]
    assert "export_layout" not in procedures[PROCEDURE_V1]
