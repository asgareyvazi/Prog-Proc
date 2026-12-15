"""PR #9 / B-005 bounded slice: guided local-file source import.

Native text/CSV/PDF-text/DOCX/XLSX extraction only. No MinerU, OCR, network service,
registered document version, inferred engineering value or automatic promotion to fact.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.engineering.authoring import EngineeringAuthoringService
from drilling_intelligence.engineering.guided_source_import import (
    SUPPORTED_IMPORT_SUFFIXES,
    create_draft_from_local_file,
    decide_local_file_item,
    import_candidates_from_file,
    is_local_file_locator,
    local_file_ref,
    read_local_file_excerpt,
    supported_import_formats,
)
from drilling_intelligence.engineering.repository import EngineeringRepository
from drilling_intelligence.engineering.source_to_draft import (
    decide_extracted_item,
    extraction_disposition,
)
from drilling_intelligence.wells.repository import WellRepository


@pytest.fixture
def hierarchy(session):
    repository = WellRepository(session)
    project = repository.get_or_create_project("Guided Import Fixture Block")
    field = repository.get_or_create_field("Guided Import Fixture Field", project=project)
    well = repository.create_well("IMPORT-01", project_id=project.id, field_id=field.id)
    return {"project": project, "field": field, "well": well}


def _text_file(tmp_path: Path) -> Path:
    path = tmp_path / "design-basis.md"
    path.write_text(
        "# Design basis\n\nControlled source paragraph one.\n\n## Hole section\n\n"
        "Controlled source paragraph two.\n",
        encoding="utf-8",
    )
    return path


def _text_variant(tmp_path: Path, suffix: str, text: str) -> Path:
    path = tmp_path / f"native-source{suffix}"
    path.write_text(text, encoding="utf-8")
    return path


def _docx_file(tmp_path: Path) -> Path:
    import docx

    document = docx.Document()
    document.add_heading("Procedure scope", level=1)
    document.add_paragraph("Controlled DOCX paragraph.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Step"
    table.cell(0, 1).text = "Owner"
    table.cell(1, 0).text = "Check valve"
    table.cell(1, 1).text = "AUTHOR INPUT REQUIRED"
    path = tmp_path / "scope.docx"
    document.save(path)
    return path


def _xlsx_file(tmp_path: Path, suffix: str = ".xlsx") -> Path:
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Plan"
    sheet.append(["Section", "Value"])
    sheet.append(["Design basis", "AUTHOR INPUT REQUIRED"])
    path = tmp_path / f"plan{suffix}"
    workbook.save(path)
    return path


def _pdf_file(tmp_path: Path) -> Path:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Controlled PDF design basis text", fontsize=12)
    path = tmp_path / "basis.pdf"
    document.save(path)
    document.close()
    return path


def _csv_file(tmp_path: Path) -> Path:
    path = tmp_path / "targets.csv"
    path.write_text("section,value\nDesign basis,AUTHOR INPUT REQUIRED\n", encoding="utf-8")
    return path


def _blank_pdf_file(tmp_path: Path) -> Path:
    """A text-layer-free PDF: the native parser must fail closed, not call OCR."""
    import pymupdf

    document = pymupdf.open()
    document.new_page()
    path = tmp_path / "scan-without-text-layer.pdf"
    document.save(path)
    document.close()
    return path


def test_supported_formats_are_native_and_explicit() -> None:
    assert SUPPORTED_IMPORT_SUFFIXES == (
        ".txt",
        ".md",
        ".markdown",
        ".log",
        ".csv",
        ".tsv",
        ".pdf",
        ".docx",
        ".xlsx",
        ".xlsm",
        ".xltx",
        ".xltm",
    )
    assert ".doc" not in SUPPORTED_IMPORT_SUFFIXES
    assert ".png" not in SUPPORTED_IMPORT_SUFFIXES
    assert "OCR" not in supported_import_formats()
    assert "mineru" not in supported_import_formats().lower()


def test_native_extractors_cover_all_advertised_formats(tmp_path: Path) -> None:
    expected_parsers: dict[Path, str] = {
        _text_file(tmp_path): "text",
        _text_variant(tmp_path, ".txt", "Native text source.\n"): "text",
        _text_variant(tmp_path, ".markdown", "# Native markdown\n\nSource text.\n"): "text",
        _text_variant(tmp_path, ".log", "2026-12-13 source log entry.\n"): "text",
        _csv_file(tmp_path): "text",
        _text_variant(tmp_path, ".tsv", "section\tvalue\nDesign basis\tSOURCE\n"): "text",
        _pdf_file(tmp_path): "pdf_text",
        _docx_file(tmp_path): "docx",
    }
    for suffix in (".xlsx", ".xlsm", ".xltx", ".xltm"):
        expected_parsers[_xlsx_file(tmp_path, suffix)] = "excel"

    for path, parser in expected_parsers.items():
        result = import_candidates_from_file(path, workspace_root=tmp_path)
        assert result["parser"] == parser
        assert result["mineru_used"] is False
        assert result["ocr_used"] is False
        assert result["registered_document_version"] is False
        assert result["candidate_count"] >= 1
        assert result["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        for candidate in result["candidates"]:
            locator = candidate["locator"]
            assert is_local_file_locator(locator)
            assert locator["sha256"] == result["sha256"]
            assert locator["parser"] == parser
            assert locator["source_locator"]
            assert locator["document_version_id"] == ""
            assert locator["version_scope"] == "local_file_bytes"
            assert locator["registered_document_version"] is False
            assert locator["mineru_used"] is False
            assert locator["ocr_used"] is False
            assert candidate["excerpt"].strip()


def test_unsupported_and_missing_sources_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="does not exist"):
        import_candidates_from_file(tmp_path / "missing.txt", workspace_root=tmp_path)
    legacy = tmp_path / "legacy.doc"
    legacy.write_bytes(b"binary")
    with pytest.raises(ValidationError, match="unsupported local source format"):
        import_candidates_from_file(legacy, workspace_root=tmp_path)
    image = tmp_path / "scan.png"
    image.write_bytes(b"not an image parser in this slice")
    with pytest.raises(ValidationError, match="unsupported local source format"):
        import_candidates_from_file(image, workspace_root=tmp_path)
    with pytest.raises(ValidationError, match="no text-layer content"):
        import_candidates_from_file(_blank_pdf_file(tmp_path), workspace_root=tmp_path)
    with pytest.raises(ValidationError, match="at least one candidate"):
        import_candidates_from_file(_text_file(tmp_path), workspace_root=tmp_path, max_items=0)


def test_local_file_program_draft_is_structure_only_and_unverified(
    session, hierarchy, tmp_path: Path
) -> None:
    repo = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    source = _text_file(tmp_path)
    record = create_draft_from_local_file(
        service,
        "program",
        source,
        content={
            "title": "Imported program",
            "author": "author-a",
            "well_id": hierarchy["well"].id,
            "code": "IMP-DRP",
        },
        workspace_root=tmp_path,
    )
    assert str(record.status) == "DRAFT"
    assert record.origin == "EXTRACTED"
    assert record.provenance[0]["source_type"] == "local_file"
    assert record.provenance[0]["parser"] == "text"
    assert record.provenance[0]["mineru_used"] is False
    assert record.provenance[0]["template"] == "professional_drilling_program_17_v2"
    sections = repo.list_program_sections(record.id)
    assert len(sections) >= 2
    for section in sections:
        assert section.completion_state == "EXTRACTED_UNVERIFIED"
        assert section.content.strip()
        assert "AUTHOR INPUT REQUIRED" not in section.content
        extracted = next(p for p in section.provenance if p.get("extracted"))
        assert is_local_file_locator(extracted["locator"])
        assert local_file_ref(extracted["locator"]) in str(section.source_reference)
    assert service.validate_program(record.id)["ready_for_review"] is False
    with pytest.raises(ValidationError, match="unknown program template"):
        create_draft_from_local_file(
            service,
            "program",
            source,
            content={
                "title": "Rejected template",
                "author": "author-a",
                "well_id": hierarchy["well"].id,
            },
            template="not-a-template",
            workspace_root=tmp_path,
        )


def test_local_file_items_cannot_use_the_legacy_registered_version_decision(
    session, hierarchy, tmp_path: Path
) -> None:
    repo = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    record = create_draft_from_local_file(
        service,
        "program",
        _text_file(tmp_path),
        content={
            "title": "No fake registered version",
            "author": "author-a",
            "well_id": hierarchy["well"].id,
        },
        workspace_root=tmp_path,
    )
    section = repo.list_program_sections(record.id)[0]
    with pytest.raises(ValidationError, match="no registered document version id"):
        decide_extracted_item(
            service,
            "program",
            record.id,
            section.id,
            decision="accept",
            expected_updated_at=service._token(repo.get_program(record.id)),
            by="reviewer-a",
        )
    unchanged = repo.list_program_sections(record.id)[0]
    assert unchanged.completion_state == "EXTRACTED_UNVERIFIED"
    assert extraction_disposition(unchanged.provenance) == "PENDING_REVIEW"


def test_local_file_program_edit_and_reject_decisions(session, hierarchy, tmp_path: Path) -> None:
    repo = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    record = create_draft_from_local_file(
        service,
        "program",
        _text_file(tmp_path),
        content={
            "title": "Program review decisions",
            "author": "author-a",
            "well_id": hierarchy["well"].id,
        },
        workspace_root=tmp_path,
    )
    section = repo.list_program_sections(record.id)[0]
    decide_local_file_item(
        service,
        "program",
        record.id,
        section.id,
        decision="edit",
        expected_updated_at=service._token(repo.get_program(record.id)),
        by="reviewer-a",
        edited_text="Author-revised controlled source paragraph.",
    )
    edited = next(s for s in repo.list_program_sections(record.id) if s.id == section.id)
    assert edited.content == "Author-revised controlled source paragraph."
    assert edited.completion_state == "SOURCE_PROVIDED"
    assert str(edited.source_reference).startswith("file:")
    assert extraction_disposition(edited.provenance) == "EDITED"

    decide_local_file_item(
        service,
        "program",
        record.id,
        section.id,
        decision="reject",
        expected_updated_at=service._token(repo.get_program(record.id)),
        by="reviewer-a",
    )
    rejected = next(s for s in repo.list_program_sections(record.id) if s.id == section.id)
    assert rejected.completion_state == "EXTRACTED_UNVERIFIED"
    assert extraction_disposition(rejected.provenance) == "REJECTED"


def test_local_file_procedure_draft_and_review_decisions(
    session, hierarchy, tmp_path: Path
) -> None:
    repo = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    source = _docx_file(tmp_path)
    record = create_draft_from_local_file(
        service,
        "procedure",
        source,
        content={
            "title": "Imported procedure",
            "created_by": "author-a",
            "well_id": hierarchy["well"].id,
        },
        workspace_root=tmp_path,
    )
    assert record.source_reference.startswith("file:")
    steps = repo.list_procedure_steps(record.id)
    assert len(steps) >= 1
    for step in steps:
        assert step.completion_state == "EXTRACTED_UNVERIFIED"
        assert step.instructions.strip()
        assert step.responsible_role in (None, "")
        assert step.acceptance_criteria in (None, "")
    assert service.validate_procedure(record.id)["ready_for_review"] is False

    first = steps[0]
    locator = next(p for p in first.provenance if p.get("extracted"))["locator"]
    excerpt = read_local_file_excerpt(locator, workspace_root=tmp_path)
    assert excerpt["ok"] is True
    assert excerpt["sha256"] == locator["sha256"]
    assert excerpt["excerpt"] == first.instructions

    decide_local_file_item(
        service,
        "procedure",
        record.id,
        first.id,
        decision="accept",
        expected_updated_at=service._token(repo.get_procedure(record.id)),
        by="reviewer-a",
    )
    accepted = next(s for s in repo.list_procedure_steps(record.id) if s.id == first.id)
    assert accepted.completion_state == "SOURCE_PROVIDED"
    assert local_file_ref(locator) in str(accepted.source_reference)

    decide_local_file_item(
        service,
        "procedure",
        record.id,
        first.id,
        decision="edit",
        expected_updated_at=service._token(repo.get_procedure(record.id)),
        by="reviewer-a",
        edited_text="Author-revised controlled instruction.",
    )
    edited = next(s for s in repo.list_procedure_steps(record.id) if s.id == first.id)
    assert edited.instructions == "Author-revised controlled instruction."
    assert edited.completion_state == "SOURCE_PROVIDED"

    decide_local_file_item(
        service,
        "procedure",
        record.id,
        first.id,
        decision="reject",
        expected_updated_at=service._token(repo.get_procedure(record.id)),
        by="reviewer-a",
    )
    rejected = next(s for s in repo.list_procedure_steps(record.id) if s.id == first.id)
    assert rejected.completion_state == "EXTRACTED_UNVERIFIED"


def test_changed_local_source_bytes_are_refused_for_source_pane(tmp_path: Path) -> None:
    source = _text_file(tmp_path)
    result = import_candidates_from_file(source, workspace_root=tmp_path)
    locator = result["candidates"][0]["locator"]
    source.write_text("# Changed\n\nDifferent bytes.\n", encoding="utf-8")
    excerpt = read_local_file_excerpt(locator, workspace_root=tmp_path)
    assert excerpt["ok"] is False
    assert "changed" in excerpt["reason"]
    assert excerpt["actual_sha256"] != locator["sha256"]


def test_relative_locator_requires_a_workspace_root(tmp_path: Path) -> None:
    source = _text_file(tmp_path)
    result = import_candidates_from_file(source, workspace_root=tmp_path)
    locator = result["candidates"][0]["locator"]
    assert not Path(locator["path"]).is_absolute()
    excerpt = read_local_file_excerpt(locator)
    assert excerpt["ok"] is False
    assert "workspace root is required" in excerpt["reason"]
    assert "actual_sha256" not in excerpt
