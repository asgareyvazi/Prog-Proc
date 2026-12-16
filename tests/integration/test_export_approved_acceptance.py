"""Approved-sample export acceptance (B-006): every format from an APPROVED record.

The draft export path (watermark, no-clobber, redaction, pagination) is covered by
``test_authoring_export_templates.py``. This file proves the *approved-document* path
end to end in a temporary workspace:

- approver attribution on the face of JSON, HTML, DOCX and PDF;
- no ``DRAFT - NOT APPROVED`` watermark anywhere on an approved artifact;
- the approved Program/Procedure pair a reviewer would actually sign off, including
  the Procedure-to-Program link;
- no-clobber publication still holds for approved exports;
- inspection staging: when ``PROG_PROC_EXPORT_SMOKE_DIR`` is set (the Windows CI
  smoke job sets it), the eight approved artifacts land in that directory so CI can
  upload them for human inspection. Without the variable everything stays inside
  pytest's ``tmp_path`` and local runs leave no side effects.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.engineering.authoring import EngineeringAuthoringService
from drilling_intelligence.engineering.export import export_record
from drilling_intelligence.engineering.repository import EngineeringRepository
from drilling_intelligence.wells.repository import WellRepository

FORMATS = ("json", "html", "docx", "pdf")
APPROVER = "qa.lead"
WATERMARK = "DRAFT - NOT APPROVED"
ATTRIBUTION = "declared attribution, not authentication"


@pytest.fixture
def hierarchy(session):
    repository = WellRepository(session)
    project = repository.get_or_create_project("Approved Export Block")
    field = repository.get_or_create_field("Approved Export Field", project=project)
    well = repository.create_well("APPR-01", project_id=project.id, field_id=field.id)
    return {"project": project, "field": field, "well": well}


def _stamp(row) -> str:
    return row.updated_at.isoformat()


def _build_approved_program(repo, service, hierarchy) -> object:
    program = repo.create_program(
        code="APR-DRP",
        title="Approved export sample program",
        summary="Approved sample summary for export acceptance.",
        author="author-a",
        created_by="author-a",
        well_id=hierarchy["well"].id,
    )
    service.add_program_section(
        program.id,
        expected_updated_at=_stamp(program),
        section_key="design_basis",
        title="Design basis",
        content="Approved sample design basis text.",
        completion_state="SOURCE_PROVIDED",
        source_reference="APPROVED-SRC-1",
    )
    program = repo.get_program(program.id)
    service.add_program_target(
        program.id,
        expected_updated_at=_stamp(program),
        name="8 1/2 in",
        hole_size_in=8.5,
        casing_program="7 in liner",
        formation_top="Approved Formation",
        planned_depth_md_value=2500.0,
        planned_depth_md_unit="m",
        planned_duration_days=12.5,
        planned_mud_weight_value=1.45,
        planned_mud_weight_unit="sg",
        planned_npt_hours=6.0,
        planned_cost_value=125000.0,
        planned_cost_unit="EUR",
    )
    program = repo.get_program(program.id)
    repo.approve_program(program.id, by=APPROVER, note="export acceptance sample")
    return repo.get_program(program.id)


def _build_linked_approved_procedure(repo, service, hierarchy, program) -> object:
    procedure = repo.create_procedure(
        code="APR-PROC",
        title="Approved export sample procedure",
        created_by="author-a",
        well_id=hierarchy["well"].id,
    )
    service.add_procedure_step(
        procedure.id,
        expected_updated_at=_stamp(procedure),
        title="Notify the crew",
        instructions="Approved sample instruction text.",
        responsible_role="driller",
        acceptance_criteria="Approved sample acceptance text.",
    )
    procedure = repo.get_procedure(procedure.id)
    service.link_procedure_to_program(
        procedure.id,
        program.id,
        expected_updated_at=_stamp(procedure),
        by="author-a",
        note="approved pair",
    )
    procedure = repo.get_procedure(procedure.id)
    repo.approve_procedure(procedure.id, by=APPROVER, note="export acceptance sample")
    return repo.get_procedure(procedure.id)


def _docx_text(path: Path) -> str:
    from docx import Document

    document = Document(str(path))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


def _pdf_text(path: Path) -> str:
    import pymupdf

    document = pymupdf.open(str(path))
    try:
        raw = "\n".join(page.get_text() for page in document)
    finally:
        document.close()
    # The PDF renderer wraps long lines at a fixed width, so flatten whitespace:
    # substring assertions must see the sentence the document actually says.
    return " ".join(raw.split())


def _assert_approved_face(text: str, *, where: str) -> None:
    assert APPROVER in text, f"{where} must name the approver"
    assert "APPROVED" in text, f"{where} must state the approved status"
    assert WATERMARK not in text, f"{where} must not carry the draft watermark"


def test_approved_program_export_carries_attribution_in_every_format(
    session, hierarchy, tmp_path
) -> None:
    repo = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    program = _build_approved_program(repo, service, hierarchy)

    results = {}
    for fmt in FORMATS:
        out = tmp_path / f"approved-program.{fmt}"
        results[fmt] = export_record(service, "program", program.id, fmt=fmt, out_path=out)
        assert out.exists() and out.stat().st_size > 0, f"{fmt} artifact missing or empty"
        assert results[fmt]["watermarked_draft"] is False
        assert results[fmt]["status"] == "APPROVED"

    payload = json.loads((tmp_path / "approved-program.json").read_text(encoding="utf-8"))
    assert payload["status"] == "APPROVED"
    assert payload["code"] == "APR-DRP"
    assert payload["targets"], "the approved sample must carry its planned target"
    _assert_approved_face(payload["export_notice"], where="JSON export_notice")
    assert ATTRIBUTION in payload["export_notice"]
    assert WATERMARK not in json.dumps(payload, ensure_ascii=False)

    html_text = (tmp_path / "approved-program.html").read_text(encoding="utf-8")
    _assert_approved_face(html_text, where="HTML")

    docx_text = _docx_text(tmp_path / "approved-program.docx")
    _assert_approved_face(docx_text, where="DOCX")
    assert ATTRIBUTION in docx_text

    pdf_text = _pdf_text(tmp_path / "approved-program.pdf")
    _assert_approved_face(pdf_text, where="PDF")
    assert ATTRIBUTION in pdf_text


def test_approved_procedure_export_links_program_and_names_approver(
    session, hierarchy, tmp_path
) -> None:
    repo = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    program = _build_approved_program(repo, service, hierarchy)
    procedure = _build_linked_approved_procedure(repo, service, hierarchy, program)

    for fmt in FORMATS:
        out = tmp_path / f"approved-procedure.{fmt}"
        result = export_record(service, "procedure", procedure.id, fmt=fmt, out_path=out)
        assert out.exists() and out.stat().st_size > 0, f"{fmt} artifact missing or empty"
        assert result["watermarked_draft"] is False
        assert result["status"] == "APPROVED"

    payload = json.loads((tmp_path / "approved-procedure.json").read_text(encoding="utf-8"))
    assert payload["status"] == "APPROVED"
    assert payload["code"] == "APR-PROC"
    assert payload["program_link"]["link_status"] == "LINKED"
    assert payload["program_link"]["program_revision"] == program.revision
    _assert_approved_face(payload["export_notice"], where="JSON export_notice")
    assert ATTRIBUTION in payload["export_notice"]
    assert WATERMARK not in json.dumps(payload, ensure_ascii=False)

    html_text = (tmp_path / "approved-procedure.html").read_text(encoding="utf-8")
    _assert_approved_face(html_text, where="HTML")

    docx_text = _docx_text(tmp_path / "approved-procedure.docx")
    _assert_approved_face(docx_text, where="DOCX")
    assert ATTRIBUTION in docx_text

    pdf_text = _pdf_text(tmp_path / "approved-procedure.pdf")
    _assert_approved_face(pdf_text, where="PDF")
    assert ATTRIBUTION in pdf_text


def test_approved_export_still_refuses_clobber(session, hierarchy, tmp_path) -> None:
    repo = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    program = _build_approved_program(repo, service, hierarchy)

    export_record(service, "program", program.id, fmt="pdf", out_path=tmp_path / "keep.pdf")
    with pytest.raises(ValidationError, match="no-clobber"):
        export_record(service, "program", program.id, fmt="pdf", out_path=tmp_path / "keep.pdf")


def test_export_smoke_staging_writes_inspection_artifacts(session, hierarchy, tmp_path) -> None:
    """Stage the approved Program/Procedure pair where CI uploads it for inspection.

    ``PROG_PROC_EXPORT_SMOKE_DIR`` (set by the Windows export-smoke job) redirects the
    staging directory; without it the artifacts stay under pytest's ``tmp_path``.
    Either way the staging contract is asserted here, not only in the workflow.
    """
    staging = Path(os.environ.get("PROG_PROC_EXPORT_SMOKE_DIR") or (tmp_path / "export-smoke"))
    repo = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    program = _build_approved_program(repo, service, hierarchy)
    procedure = _build_linked_approved_procedure(repo, service, hierarchy, program)

    staged: list[Path] = []
    for kind, record in (("program", program), ("procedure", procedure)):
        for fmt in FORMATS:
            out = staging / f"approved-{kind}.{fmt}"
            export_record(service, kind, record.id, fmt=fmt, out_path=out)
            staged.append(out)

    assert len(staged) == 8
    for path in staged:
        assert path.exists() and path.stat().st_size > 0, f"{path.name} missing or empty"

    # Byte-level identity of the two binary formats, so an empty or mislabeled file
    # cannot pass as an inspection artifact.
    for docx_path in staging.glob("*.docx"):
        assert docx_path.read_bytes()[:2] == b"PK", f"{docx_path.name} is not a DOCX (zip)"
    for pdf_path in staging.glob("*.pdf"):
        assert pdf_path.read_bytes()[:5] == b"%PDF-", f"{pdf_path.name} is not a PDF"

    for docx_path in staging.glob("*.docx"):
        _assert_approved_face(_docx_text(docx_path), where=docx_path.name)
    for pdf_path in staging.glob("*.pdf"):
        _assert_approved_face(_pdf_text(pdf_path), where=pdf_path.name)


def test_source_register_and_cover_page_render_in_every_format(
    session, hierarchy, tmp_path
) -> None:
    """PR #10 bounded slice: cover page, approval rows and source register everywhere."""
    import zipfile

    import pymupdf

    repo = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    program = _build_approved_program(repo, service, hierarchy)

    for fmt in FORMATS:
        export_record(service, "program", program.id, fmt=fmt, out_path=tmp_path / f"reg.{fmt}")

    payload = json.loads((tmp_path / "reg.json").read_text(encoding="utf-8"))
    assert payload["approver"] == APPROVER
    assert payload["approved_at"]
    register = payload["source_register"]
    assert register, "the approved sample cites a controlled source"
    kinds = {entry["kind"] for entry in register}
    assert "program_section" in kinds
    section_entry = next(e for e in register if e["kind"] == "program_section")
    assert section_entry["source_reference"] == "APPROVED-SRC-1"

    html_text = (tmp_path / "reg.html").read_text(encoding="utf-8")
    assert "Source register" in html_text
    assert "APPROVED-SRC-1" in html_text

    docx_text = _docx_text(tmp_path / "reg.docx")
    assert "Source register" in docx_text
    assert "APPROVED-SRC-1" in docx_text
    assert "Approved by" in docx_text
    assert APPROVER in docx_text
    with zipfile.ZipFile(tmp_path / "reg.docx") as archive:
        document_xml = archive.read("word/document.xml").decode("utf-8")
    assert 'w:type="page"' in document_xml, "DOCX cover must end with a page break"

    document = pymupdf.open(str(tmp_path / "reg.pdf"))
    try:
        assert document.page_count >= 2, "cover page plus at least one body page"
        cover_text = " ".join(document[0].get_text().split())
        body_text = " ".join("".join(page.get_text() for page in document[1:]).split())
    finally:
        document.close()
    assert "Code: APR-DRP" in cover_text
    assert "Status: APPROVED" in cover_text
    assert APPROVER in cover_text
    assert "Source register" in body_text
    assert "APPROVED-SRC-1" in body_text


def test_export_without_sources_says_so_in_the_source_register(
    session, hierarchy, tmp_path
) -> None:
    repo = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    program = repo.create_program(
        code="APR-BARE",
        title="Approved program without external sources",
        author="author-a",
        created_by="author-a",
        well_id=hierarchy["well"].id,
    )
    repo.approve_program(program.id, by=APPROVER, note="no sources to declare")

    for fmt in ("json", "html", "pdf"):
        export_record(service, "program", program.id, fmt=fmt, out_path=tmp_path / f"bare.{fmt}")

    payload = json.loads((tmp_path / "bare.json").read_text(encoding="utf-8"))
    assert payload["source_register"] == []
    html_text = (tmp_path / "bare.html").read_text(encoding="utf-8")
    assert "No external sources recorded." in html_text
    pdf_text = _pdf_text(tmp_path / "bare.pdf")
    assert "No external sources recorded." in pdf_text


def test_approved_export_appendices_render_revision_and_approval(
    session, hierarchy, tmp_path
) -> None:
    """Approved Program appendices: real revision history and declared approval blocks."""
    repo = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    program = _build_approved_program(repo, service, hierarchy)

    export_record(service, "program", program.id, fmt="json", out_path=tmp_path / "app.json")
    payload = json.loads((tmp_path / "app.json").read_text(encoding="utf-8"))
    history = payload["revision_history"]
    assert history, "the appendices must show the stored revision rows"
    assert history[0]["is_current"] is True
    assert history[0]["status"] == "APPROVED"

    export_record(service, "program", program.id, fmt="docx", out_path=tmp_path / "app.docx")
    docx_text = _docx_text(tmp_path / "app.docx")
    assert "Appendices" in docx_text
    assert "Revision history" in docx_text
    assert "Approval blocks" in docx_text
    assert "Outstanding owner decisions" in docx_text
    assert f"Approved by: {APPROVER}" in docx_text
    assert "declared attribution, not authentication" in docx_text
    assert "No outstanding owner decision recorded" in docx_text
    assert WATERMARK not in docx_text

    export_record(service, "program", program.id, fmt="pdf", out_path=tmp_path / "app.pdf")
    pdf_text = _pdf_text(tmp_path / "app.pdf")
    assert "Appendices" in pdf_text
    assert "Revision history" in pdf_text
    assert "Approval blocks" in pdf_text
    assert f"Approved by: {APPROVER}" in pdf_text
    assert "No outstanding owner decision recorded" in pdf_text
    assert WATERMARK not in pdf_text
