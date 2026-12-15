"""Guided local-file import into a structure-only Program/Procedure DRAFT.

This is the PR #9 / B-005 import slice. It reads a *local* source file with the repository's
existing native extractors (text/CSV/TSV, PDF text layer, DOCX, XLSX/XLSM/XLTX/XLTM) and
creates EXTRACTED_UNVERIFIED sections or steps. It never uses MinerU, OCR, a network service,
or an inferred engineering value. Every candidate carries a hash-verified source locator and
parser identity; the author must accept/edit/reject each item before it can be considered
SOURCE_PROVIDED. Actor strings remain declared attribution, not authentication.

The legacy registered-document path in :mod:`source_to_draft` is unchanged. Local-file items
are deliberately distinguished with ``source_type == "local_file"`` and an empty
``document_version_id``, so the UI and the legacy decision path cannot mistake them for a
registered document version or fabricate one.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from ..core.errors import ExtractionError, ValidationError
from ..database.models import ProcedureStep, ProgramSection
from .source_to_draft import (
    DISPOSITION_ACCEPTED,
    DISPOSITION_COMPLETION_STATE,
    DISPOSITION_EDITED,
    DISPOSITION_REJECTED,
    check_disposition_transition,
    disposition_event,
    extraction_disposition,
    normalize_kind,
)
from .templates import PROCEDURE_TEMPLATES, PROGRAM_TEMPLATES

#: Native, non-OCR extractors only. ``.doc`` and scanned/image-only PDFs are not qualified.
SUPPORTED_IMPORT_SUFFIXES: tuple[str, ...] = (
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

_MAX_EXCERPT = 1200
_LOCAL_DOCUMENT_ID = "local-file"


def supported_import_formats() -> str:
    """Human-readable list for the Qt import dialog and status text."""
    return ", ".join(SUPPORTED_IMPORT_SUFFIXES)


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _relative_path(path: Path, workspace_root: str | Path | None) -> str:
    if workspace_root is not None:
        try:
            return str(path.resolve().relative_to(Path(workspace_root).resolve()))
        except ValueError:
            pass
    return str(path.resolve())


def _candidate_locator(
    *,
    rel_path: str,
    filename: str,
    sha256: str,
    parser: str,
    parser_version: str,
    routing: dict[str, Any],
    source_locator: dict[str, Any],
    ref: str,
    line_start: int,
    line_end: int,
    excerpt: str,
) -> dict[str, Any]:
    """A bounded, hash-verified locator for one local-file candidate."""
    return {
        "source_type": "local_file",
        "document_id": _LOCAL_DOCUMENT_ID,
        # Empty by design: a local file has no registered document version. The legacy
        # decision path must refuse this locator instead of inventing a version identity.
        "document_version_id": "",
        "version_scope": "local_file_bytes",
        "path": rel_path,
        "filename": filename,
        "sha256": sha256,
        "parser": parser,
        "parser_version": parser_version,
        "routing": routing,
        "source_locator": source_locator,
        "ref": ref,
        "line_start": line_start,
        "line_end": line_end,
        "excerpt": excerpt,
        "mineru_used": False,
        "ocr_used": False,
        "registered_document_version": False,
    }


def _candidate(
    *,
    sequence: int,
    excerpt: str,
    suggested_title: str,
    provenance: Any,
    base: dict[str, Any],
) -> dict[str, Any]:
    source_locator: dict[str, Any] = {}
    ref = base["ref"]
    if provenance is not None:
        payload = provenance.to_dict()
        source_locator = dict(payload.get("locator") or {})
        ref = provenance.ref or ref
    locator = _candidate_locator(
        rel_path=base["rel_path"],
        filename=base["filename"],
        sha256=base["sha256"],
        parser=base["parser"],
        parser_version=base["parser_version"],
        routing=base["routing"],
        source_locator=source_locator,
        ref=ref,
        line_start=int(source_locator.get("line_start") or 0),
        line_end=int(source_locator.get("line_end") or 0),
        excerpt=excerpt,
    )
    candidate_id = hashlib.sha256(f"{base['sha256']}:{sequence}:{ref}".encode()).hexdigest()[:16]
    return {
        "candidate_id": candidate_id,
        "locator": locator,
        "excerpt": excerpt[:_MAX_EXCERPT],
        "suggested_title": suggested_title[:120],
        "state": "EXTRACTED_UNVERIFIED",
    }


def import_candidates_from_file(
    path: str | Path,
    *,
    workspace_root: str | Path | None = None,
    max_items: int = 40,
) -> dict[str, Any]:
    """Read one local source file and return hash-verified extraction candidates.

    Only the repository's built-in native extractors are used. MinerU and OCR are explicitly
    disabled; a PDF without a usable text layer produces no candidates and an honest refusal.
    """
    from ..extraction.interfaces import ExtractionContext
    from ..extraction.registry import default_extractors
    from ..extraction.router import DocumentRouter

    source = Path(path)
    if max_items < 1:
        raise ValidationError(
            "local-file import requires at least one candidate", max_items=max_items
        )
    if not source.is_file():
        raise ValidationError("local source file does not exist", path=str(source))
    suffix = source.suffix.lower()
    if suffix not in SUPPORTED_IMPORT_SUFFIXES:
        raise ValidationError(
            "unsupported local source format; OCR/MinerU and legacy binary .doc are NOT QUALIFIED",
            suffix=suffix,
            supported=list(SUPPORTED_IMPORT_SUFFIXES),
        )
    raw = source.read_bytes()
    sha256 = _sha256_bytes(raw)
    rel_path = _relative_path(source, workspace_root)
    context = ExtractionContext(
        path=source,
        filename=source.name,
        sha256=sha256,
        extension=suffix,
        size_bytes=len(raw),
        document_id=_LOCAL_DOCUMENT_ID,
        document_version_id="",
    )
    router = DocumentRouter(default_extractors(), mineru_available=False, settings=None)
    stable = False
    try:
        document, decision, extractor = router.extract(context)
        # Re-read the physical bytes after extraction. A source replaced while the parser
        # was running must not be attributed to the SHA recorded on the candidates.
        stable = _sha256_bytes(source.read_bytes()) == sha256
    except ExtractionError as exc:
        raise ValidationError(
            "native extraction failed; no OCR/MinerU fallback is permitted for guided import",
            filename=source.name,
            suffix=suffix,
            detail=str(exc),
        ) from exc
    except OSError as exc:
        raise ValidationError(
            "local source file became unreadable during import",
            filename=source.name,
            detail=str(exc),
        ) from exc
    if not stable:
        raise ValidationError(
            "local source bytes changed during import; re-import the new version",
            filename=source.name,
            expected_sha256=sha256,
        )

    base = {
        "rel_path": rel_path,
        "filename": source.name,
        "sha256": sha256,
        "parser": decision.extractor,
        "parser_version": decision.extractor_version,
        "routing": decision.to_dict(),
        "ref": f"{source.name} > {decision.extractor}",
    }
    candidates: list[dict[str, Any]] = []
    for paragraph in document.paragraphs:
        text = str(paragraph.text or "").strip()
        if not text:
            continue
        first_line = text.splitlines()[0].strip()
        candidates.append(
            _candidate(
                sequence=len(candidates) + 1,
                excerpt=text,
                suggested_title=first_line[:80] or f"Imported paragraph {len(candidates) + 1}",
                provenance=paragraph.provenance,
                base=base,
            )
        )
        if len(candidates) >= max_items:
            break
    if len(candidates) < max_items:
        for table in document.tables:
            text = table.text().strip()
            if not text:
                continue
            caption = str(table.caption or "").strip()
            anchor = str(table.anchor or "").strip()
            title = caption or f"Imported table {anchor or len(candidates) + 1}"
            candidates.append(
                _candidate(
                    sequence=len(candidates) + 1,
                    excerpt=text,
                    suggested_title=title,
                    provenance=table.provenance,
                    base=base,
                )
            )
            if len(candidates) >= max_items:
                break
    if not candidates:
        raise ValidationError(
            "no text-layer content could be extracted; scanned/image-only PDF and OCR are NOT QUALIFIED",
            filename=source.name,
            suffix=suffix,
            parser=decision.extractor,
            diagnostics=list(document.diagnostics),
        )
    return {
        "source_type": "local_file",
        "path": rel_path,
        "filename": source.name,
        "suffix": suffix,
        "sha256": sha256,
        "parser": decision.extractor,
        "parser_version": decision.extractor_version,
        "extractor": extractor.name,
        "routing": decision.to_dict(),
        "diagnostics": list(document.diagnostics),
        "mineru_used": False,
        "ocr_used": False,
        "registered_document_version": False,
        "candidate_count": len(candidates),
        "candidates": candidates,
    }


def _default_template(kind: str) -> str:
    return (
        "professional_drilling_program_17_v2"
        if kind == "program"
        else "standard_operational_procedure_v2"
    )


def create_draft_from_local_file(
    service: Any,
    kind: str,
    path: str | Path,
    *,
    content: dict[str, Any],
    template: str | None = None,
    workspace_root: str | Path | None = None,
    max_items: int = 40,
) -> Any:
    """Create a DRAFT whose sections/steps are hash-verified local-file candidates.

    No extracted text is promoted to engineering fact: every item remains
    ``EXTRACTED_UNVERIFIED`` with an explicit local-file locator. The selected template supplies
    only provenance metadata here; imported candidates, not template placeholders, are the
    DRAFT's visible items.
    """
    singular = normalize_kind(kind)
    imported = import_candidates_from_file(path, workspace_root=workspace_root, max_items=max_items)
    template = template or _default_template(singular)
    catalog = PROGRAM_TEMPLATES if singular == "program" else PROCEDURE_TEMPLATES
    if template not in catalog:
        raise ValidationError(
            f"unknown {singular} template", available=sorted(catalog), got=template
        )
    author_key = "author" if singular == "program" else "created_by"
    title = content.get("title") or f"Draft from {imported['filename']}"
    author = content.get(author_key)
    if not isinstance(title, str) or not title.strip():
        raise ValidationError("local-file import requires a non-empty title")
    if not isinstance(author, str) or not author.strip():
        raise ValidationError(f"local-file import requires non-empty {author_key!r} attribution")

    provenance = [
        {
            "source": "local_file",
            "source_type": "local_file",
            "path": imported["path"],
            "filename": imported["filename"],
            "suffix": imported["suffix"],
            "sha256": imported["sha256"],
            "parser": imported["parser"],
            "parser_version": imported["parser_version"],
            "routing": imported["routing"],
            "diagnostics": imported["diagnostics"],
            "template": template,
            "kind": "structure_only_extracted_unverified",
            "mineru_used": False,
            "ocr_used": False,
            "registered_document_version": False,
        }
    ]
    common_scope = {
        "well_id": content.get("well_id"),
        "field_id": content.get("field_id"),
        "project_id": content.get("project_id"),
    }
    if singular == "program":
        record = service.repository.create_program(
            title=title.strip(),
            code=str(content.get("code") or ""),
            summary=str(content.get("summary") or ""),
            author=author,
            created_by=author,
            origin="EXTRACTED",
            provenance=provenance,
            **common_scope,
        )
        token = service._token(record)
        for sequence, cand in enumerate(imported["candidates"], start=1):
            service.add_program_section(
                record.id,
                expected_updated_at=token,
                sequence=sequence,
                section_key=f"imported_{cand['candidate_id']}",
                title=cand["suggested_title"],
                content=cand["excerpt"],
                completion_state="EXTRACTED_UNVERIFIED",
                source_reference=local_file_ref(cand["locator"]),
                origin="EXTRACTED",
                provenance=[
                    *provenance,
                    {
                        "extracted": True,
                        "source_type": "local_file",
                        "candidate_id": cand["candidate_id"],
                        "locator": cand["locator"],
                    },
                ],
            )
            token = service._token(record)
    else:
        record = service.repository.create_procedure(
            title=title.strip(),
            code=str(content.get("code") or ""),
            procedure_type=str(content.get("procedure_type") or "general"),
            description=str(content.get("description") or ""),
            created_by=author,
            origin="EXTRACTED",
            provenance=provenance,
            **common_scope,
        )
        record.source_reference = f"file:{imported['path']}#{imported['sha256'][:12]}"
        service._touch(record)
        token = service._token(record)
        for sequence, cand in enumerate(imported["candidates"], start=1):
            service.add_procedure_step(
                record.id,
                expected_updated_at=token,
                sequence=sequence,
                title=cand["suggested_title"],
                instructions=cand["excerpt"],
                completion_state="EXTRACTED_UNVERIFIED",
                source_reference=local_file_ref(cand["locator"]),
                provenance=[
                    *provenance,
                    {
                        "extracted": True,
                        "source_type": "local_file",
                        "candidate_id": cand["candidate_id"],
                        "locator": cand["locator"],
                    },
                ],
            )
            token = service._token(record)
    service.session.flush()
    return record


def is_local_file_locator(locator: Any) -> bool:
    return isinstance(locator, dict) and str(locator.get("source_type")) == "local_file"


def local_file_ref(locator: dict[str, Any]) -> str:
    """Bounded human reference used as the item's source_reference after acceptance."""
    sha = str(locator.get("sha256") or "")[:12]
    ref = str(locator.get("ref") or "locator not recorded")
    return f"file:{locator.get('path', '')}#{sha}:{ref}"


def read_local_file_excerpt(
    locator: dict[str, Any], *, workspace_root: str | Path | None = None
) -> dict[str, Any]:
    """Re-read and hash-verify the local file before showing its stored excerpt.

    The candidate excerpt is persisted with the item; the physical bytes are re-hashed so a
    replaced file cannot be silently attributed to the old SHA. This is not a registered
    document version and no OCR/MinerU is involved.
    """
    if not is_local_file_locator(locator):
        return {"ok": False, "reason": "not a local-file locator"}
    raw_path = Path(str(locator.get("path") or ""))
    if not raw_path.is_absolute():
        if workspace_root is None:
            return {
                "ok": False,
                "reason": "a workspace root is required for a relative local-file locator",
            }
        raw_path = Path(workspace_root) / raw_path
    if not raw_path.is_file():
        return {"ok": False, "reason": "local source file is unavailable"}
    try:
        raw = raw_path.read_bytes()
    except OSError as exc:
        return {"ok": False, "reason": f"local source file is unreadable: {exc}"}
    actual = _sha256_bytes(raw)
    expected = str(locator.get("sha256") or "")
    if actual != expected:
        return {
            "ok": False,
            "reason": "local source bytes changed; re-import the new version",
            "expected_sha256": expected,
            "actual_sha256": actual,
        }
    return {
        "ok": True,
        "sha256": actual,
        "excerpt": str(locator.get("excerpt") or ""),
        "ref": str(locator.get("ref") or ""),
        "parser": str(locator.get("parser") or ""),
    }


def decide_local_file_item(
    service: Any,
    kind: str,
    record_id: str,
    item_id: str,
    *,
    decision: str,
    expected_updated_at: str,
    by: str,
    edited_text: str | None = None,
) -> Any:
    """Accept/edit/reject one local-file candidate without faking a registered version."""
    singular = normalize_kind(kind)
    decision = str(decision).strip().lower()
    if decision not in {"accept", "edit", "reject"}:
        raise ValidationError("decision must be accept, edit, or reject")
    if not str(by or "").strip():
        raise ValidationError("extraction decisions require a declared actor attribution")
    if decision == "edit" and (edited_text is None or not str(edited_text).strip()):
        raise ValidationError("edit decision requires non-empty replacement text")
    canonical = {
        "accept": DISPOSITION_ACCEPTED,
        "edit": DISPOSITION_EDITED,
        "reject": DISPOSITION_REJECTED,
    }[decision]

    if singular == "program":
        record = service.repository.get_program(record_id)
        row = service.session.get(ProgramSection, str(item_id))
        if row is None or row.program_id != record.id:
            raise ValidationError("section does not belong to this Program revision")
        update = service.update_program_section
        text_field = "content"
    else:
        record = service.repository.get_procedure(record_id)
        row = service.session.get(ProcedureStep, str(item_id))
        if row is None or row.procedure_id != record.id:
            raise ValidationError("step does not belong to this Procedure revision")
        update = service.update_procedure_step
        text_field = "instructions"

    provenance = list(row.provenance or [])
    extracted = next(
        (
            p
            for p in provenance
            if isinstance(p, dict)
            and p.get("extracted")
            and is_local_file_locator(p.get("locator"))
        ),
        None,
    )
    if extracted is None:
        raise ValidationError("item is not a local-file extracted candidate")
    locator = extracted["locator"]
    check_disposition_transition(extraction_disposition(provenance), canonical)
    changes: dict[str, Any] = {
        "completion_state": DISPOSITION_COMPLETION_STATE[canonical],
    }
    if canonical in (DISPOSITION_ACCEPTED, DISPOSITION_EDITED):
        changes["source_reference"] = local_file_ref(locator)
    if decision == "edit":
        changes[text_field] = str(edited_text)
    provenance.append(
        disposition_event(
            canonical,
            by=by,
            candidate_id=str(item_id),
            document_id=_LOCAL_DOCUMENT_ID,
            version_id=f"local:{locator['sha256']}",
            sha256=str(locator["sha256"]),
            locator=locator,
            edited=(decision == "edit"),
        )
    )
    changes["provenance"] = provenance
    return update(
        record.id,
        item_id,
        expected_updated_at=expected_updated_at,
        changes=changes,
    )
