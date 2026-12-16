"""Controlled export of Program/Procedure revisions to JSON, HTML, DOCX and PDF.

Every exported artifact carries the record's exact lifecycle status and revision. A DRAFT
revision is watermarked ``DRAFT - NOT APPROVED`` on every format; an approved revision names
the exact approver attribution and timestamp recorded on the record. Export is read-only
against the workspace and publishes race-safe: the destination is claimed atomically with
``O_CREAT|O_EXCL`` semantics (hard-link publication), so a concurrent creator can never be
silently overwritten.

Full fidelity is the default. An opt-in ``redact=True`` produces a copy in which only
schema-defined local path values (Windows drive paths, UNC paths, POSIX absolute paths,
``file://`` URIs) are masked under a recorded policy version; canonical records are never
mutated. Values are always rendered with their explicitly stored unit - never a hard-coded
display unit.

Actor strings are declared attributions, not authentication; the export says so on its face.
"""

from __future__ import annotations

import errno
import html
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from ..core.errors import ValidationError

FORMATS = ("json", "html", "docx", "pdf")

_WATERMARK = "DRAFT - NOT APPROVED"

#: Version of the opt-in source-path redaction policy applied to redacted exports.
REDACTION_POLICY_VERSION = "path-redaction-v1"

_PATH_PATTERNS = (
    re.compile(r"^[A-Za-z]:[\\/]"),  # Windows drive path
    re.compile(r"^\\\\[^\\]+\\"),  # UNC path
    re.compile(r"^file://", re.IGNORECASE),  # file URI
    re.compile(r"^/(?:[^\s/]+/)*[^\s]*$"),  # POSIX absolute path
)

_REDACTED = "[REDACTED: local path]"


def _is_local_path(value: str) -> bool:
    """True only for strings that are unambiguously local filesystem paths."""
    stripped = value.strip()
    if not stripped or len(stripped) > 4096:
        return False
    return any(pattern.match(stripped) for pattern in _PATH_PATTERNS)


def _redact_paths(value: Any) -> Any:
    """Recursively mask local path values inside provenance-style structures.

    Only strings that are unambiguous local paths are masked; ordinary engineering text
    containing a slash or colon is preserved verbatim.
    """
    if isinstance(value, str):
        return _REDACTED if _is_local_path(value) else value
    if isinstance(value, list):
        return [_redact_paths(item) for item in value]
    if isinstance(value, dict):
        return {key: _redact_paths(item) for key, item in value.items()}
    return value


def _fmt(value: Any, unit: Any) -> str:
    """Render a value with its explicitly stored unit; never invent or convert one."""
    if value is None or value == "":
        return "-"
    if unit is None or str(unit).strip() == "":
        return f"{value} [unit missing]"
    return f"{value} {unit}"


def _provenance_label(provenance: Any) -> str:
    """Compact one-line rendering of stored provenance entries for the source register."""
    parts: list[str] = []
    for item in provenance or []:
        if isinstance(item, dict):
            parts.append("; ".join(f"{key}={value}" for key, value in item.items()))
        else:
            parts.append(str(item))
    return "; ".join(parts)


def _collect_source_register(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """The source register: every record, section/step or target that carries a source.

    Built from stored fields only - never an inferred citation - and assembled before
    redaction so a redacted export masks local paths in the register like everywhere
    else. Empty entries are omitted; an empty list renders as "No external sources
    recorded."
    """
    entries: list[dict[str, Any]] = []

    def add(kind: str, label: str, source_reference: Any, provenance: Any) -> None:
        source = str(source_reference or "").strip()
        prov = list(provenance or [])
        if not source and not prov:
            return
        entries.append(
            {
                "kind": kind,
                "label": label,
                "source_reference": source,
                "provenance": prov,
            }
        )

    label = str(payload.get("code") or payload.get("id") or "")
    if payload.get("record_type") == "program":
        add("program_record", label, "", payload.get("provenance"))
        for section in payload.get("sections", []):
            add(
                "program_section",
                str(section.get("title") or section.get("section_key") or ""),
                section.get("source_reference"),
                section.get("provenance"),
            )
        for target in payload.get("targets", []):
            add(
                "program_target",
                str(target.get("name") or target.get("sequence") or ""),
                "",
                target.get("provenance"),
            )
    else:
        add(
            "procedure_record",
            label,
            payload.get("source_reference"),
            payload.get("provenance"),
        )
        for step in payload.get("steps", []):
            add(
                "procedure_step",
                str(step.get("title") or step.get("sequence") or ""),
                step.get("source_reference"),
                step.get("provenance"),
            )
    return entries


#: PR #10 layout contract (PROFESSIONAL_PROGRAM_EXPORT_LAYOUT): sections A, D, J and Q
#: start a new page in DOCX/PDF "when available" — i.e. when the section's letter can be
#: derived from its canonical key or title.
_PAGE_BREAK_LETTERS = frozenset("ADJQ")

#: Sentinel inside the PDF line flow: force the next line onto a fresh page.
_PAGE_BREAK_SENTINEL = "\f"


def _section_letter(section: dict[str, Any]) -> str | None:
    """Letter A-Q of a canonical template section, or None when it cannot be derived.

    Derived only from stored structure (``section_key`` first segment or a lettered
    title); never invented for hand-built sections.
    """
    key = str(section.get("section_key") or "")
    head = key.split("_", 1)[0]
    if len(head) == 1 and head.isalpha() and "a" <= head.lower() <= "q":
        return head.upper()
    match = re.match(r"^([A-Qa-q])\s*[-.\s]", str(section.get("title") or ""))
    if match:
        return match.group(1).upper()
    return None


def _toc_entries(payload: dict[str, Any]) -> list[str]:
    """Table-of-contents lines: lettered label, stored title, explicit state.

    The state is the record's stored ``completion_state`` (e.g.
    ``OWNER_DECISION_REQUIRED``) verbatim — the layout contract requires an explicit
    placeholder state, so nothing is smoothed over or inferred here.
    """
    entries: list[str] = []
    for section in payload.get("sections", []):
        letter = _section_letter(section)
        label = letter if letter else str(section.get("sequence") or "-")
        state = str(section.get("completion_state") or "-")
        entries.append(f"{label}. {section.get('title', '')} — [{state}]")
    return entries


def _section_anchor(section: dict[str, Any], fallback: int) -> str:
    """Stable HTML anchor for a section: its letter when known, else its sequence."""
    letter = _section_letter(section)
    return f"section-{letter.lower() if letter else section.get('sequence') or fallback}"


def _outstanding_owner_decisions(payload: dict[str, Any]) -> list[str]:
    """Appendix lines for decisions the record itself shows as still outstanding.

    Derived strictly from stored fields: a non-APPROVED lifecycle status and sections
    whose stored completion state is exactly ``OWNER_DECISION_REQUIRED``. No decision,
    owner or deadline is invented.
    """
    status = str(payload.get("status", "")).upper()
    lines: list[str] = []
    if status != "APPROVED":
        lines.append(f"Lifecycle approval not recorded (status: {status or 'UNKNOWN'}).")
    for section in payload.get("sections", []):
        if str(section.get("completion_state") or "") == "OWNER_DECISION_REQUIRED":
            letter = _section_letter(section)
            label = letter if letter else str(section.get("sequence") or "-")
            lines.append(f"Section {label} ({section.get('title', '')}): OWNER_DECISION_REQUIRED.")
    if not lines:
        lines.append("No outstanding owner decision recorded in this export.")
    return lines


def _status_line(record: Any) -> str:
    status = str(getattr(record, "status", "") or "").upper()
    revision = getattr(record, "revision", None)
    label = f"Revision {revision}" if revision is not None else "Revision"
    if status == "APPROVED":
        approver = getattr(record, "approver", None) or getattr(record, "approved_by", None)
        approved_at = getattr(record, "approved_at", None)
        who = f" by {approver}" if approver else ""
        when = f" at {approved_at.isoformat()}" if approved_at else ""
        return f"{label} — APPROVED{who}{when} (declared attribution, not authentication)"
    return f"{label} — {_WATERMARK}"


def _record_payload(service: Any, kind: str, record_id: str, *, redact: bool) -> dict[str, Any]:
    """Build the complete, structured payload for one exact revision."""
    if kind == "program":
        record = service.repository.get_program(record_id)
        sections = service.repository.list_program_sections(record_id)
        target_rows = service.repository.list_targets(record_id)
        payload: dict[str, Any] = {
            "record_type": "program",
            "id": record.id,
            "code": record.code,
            "title": record.title,
            "revision": record.revision,
            "revision_label": record.revision_label,
            "is_current": record.is_current,
            "status": record.status,
            "summary": record.summary,
            "well_id": record.well_id,
            "author": record.author,
            "created_by": record.created_by,
            "status_note": record.status_note,
            "approver": getattr(record, "approver", None),
            "approved_at": getattr(record, "approved_at", None),
            "reviewer": getattr(record, "reviewer", None),
            "provenance": list(getattr(record, "provenance", None) or []),
            # Real stored revisions of this code, newest first (export appendices).
            "revision_history": [
                {
                    "id": row.id,
                    "revision": row.revision,
                    "revision_label": row.revision_label,
                    "status": str(row.status or ""),
                    "is_current": bool(row.is_current),
                }
                for row in service.repository.list_program_revisions(record.code)
            ],
            "sections": [
                {
                    "id": s.id,
                    "sequence": s.sequence,
                    "section_key": s.section_key,
                    "title": s.title,
                    "content": s.content,
                    "completion_state": s.completion_state,
                    "source_reference": s.source_reference,
                    "provenance": s.provenance,
                    "origin": s.origin,
                }
                for s in sections
            ],
            "targets": [
                {
                    "id": t.id,
                    "sequence": t.sequence,
                    "name": t.name,
                    "hole_size_in": t.hole_size_in,
                    "casing_program": t.casing_program,
                    "formation_top": t.formation_top,
                    "planned_depth_md_value": t.planned_depth_md_value,
                    "planned_depth_md_unit": t.planned_depth_md_unit,
                    "planned_duration_days": t.planned_duration_days,
                    "planned_mud_weight_value": t.planned_mud_weight_value,
                    "planned_mud_weight_unit": t.planned_mud_weight_unit,
                    "planned_npt_hours": t.planned_npt_hours,
                    "planned_cost_value": t.planned_cost_value,
                    "planned_cost_unit": t.planned_cost_unit,
                    "provenance": t.provenance,
                    "origin": t.origin,
                }
                for t in target_rows
            ],
        }
    elif kind == "procedure":
        record = service.repository.get_procedure(record_id)
        steps = service.repository.list_procedure_steps(record_id)
        payload = {
            "record_type": "procedure",
            "id": record.id,
            "code": record.code,
            "title": record.title,
            "procedure_type": record.procedure_type,
            "revision": record.revision,
            "revision_label": record.revision_label,
            "is_current": record.is_current,
            "status": record.status,
            "description": record.description,
            "well_id": record.well_id,
            "created_by": record.created_by,
            "source_reference": record.source_reference,
            "status_note": record.status_note,
            "author": getattr(record, "created_by", None),
            "approver": getattr(record, "approved_by", None) or getattr(record, "approver", None),
            "approved_at": getattr(record, "approved_at", None),
            "reviewer": getattr(record, "reviewer", None),
            "provenance": list(getattr(record, "provenance", None) or []),
            "program_link": service.procedure_program_link(record_id),
            "steps": [
                {
                    "id": s.id,
                    "sequence": s.sequence,
                    "title": s.title,
                    "completion_state": s.completion_state,
                    "instructions": s.instructions,
                    "responsible_role": s.responsible_role,
                    "equipment": s.equipment,
                    "preconditions": s.preconditions,
                    "parameters": s.parameters,
                    "expected_result": s.expected_result,
                    "acceptance_criteria": s.acceptance_criteria,
                    "evidence_required": s.evidence_required,
                    "hold_point": s.hold_point,
                    "safety_controls": s.safety_controls,
                    "contingency": s.contingency,
                    "source_reference": s.source_reference,
                    "provenance": s.provenance,
                }
                for s in steps
            ],
        }
    else:
        raise ValidationError("record_type must be 'program' or 'procedure'")
    # Assembled before redaction so a redacted export masks local paths in the register.
    payload["source_register"] = _collect_source_register(payload)
    if redact:
        # Redact only schema-defined path-bearing structures; engineering text is untouched.
        payload = _redact_paths(payload)
        payload["redaction"] = {"applied": True, "policy": REDACTION_POLICY_VERSION}
    else:
        payload["redaction"] = {"applied": False, "policy": REDACTION_POLICY_VERSION}
    payload["export_notice"] = _status_line(record)
    payload["attribution_notice"] = (
        "Actor strings are declared attributions, not authenticated identities. "
        "This document is not an engineering certification."
    )
    return payload


_TARGET_COLUMNS = (
    ("name", "Section"),
    ("hole_size_in", "Hole size (in)"),
    ("casing_program", "Casing program"),
    ("formation_top", "Formation top"),
    ("planned_depth_md_value", "Planned depth"),
    ("planned_depth_md_unit", "Depth unit"),
    ("planned_duration_days", "Duration (days)"),
    ("planned_mud_weight_value", "Mud weight"),
    ("planned_mud_weight_unit", "MW unit"),
    ("planned_npt_hours", "NPT allowance (h)"),
    ("planned_cost_value", "Planned cost"),
    ("planned_cost_unit", "Currency/unit"),
)


def _render_html(payload: dict[str, Any]) -> str:
    esc = html.escape
    status = str(payload.get("status", "")).upper()
    watermark = _WATERMARK if status != "APPROVED" else "APPROVED"
    redaction = payload.get("redaction", {})
    parts = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'>",
        f"<title>{esc(str(payload.get('title', '')))}</title>",
        "<style>body{font-family:sans-serif;margin:2em}"
        ".watermark{color:#b00;font-weight:bold;border:2px solid #b00;"
        "padding:.4em;display:inline-block;margin:.6em 0}"
        "table{border-collapse:collapse}td,th{border:1px solid #999;padding:4px 8px}"
        "h2{margin-top:1.4em}</style></head><body>",
        f"<h1>{esc(str(payload.get('title', '')))}</h1>",
        f"<p class='watermark'>{esc(watermark)}</p>",
        f"<p>{esc(str(payload.get('export_notice', '')))}</p>",
    ]
    if redaction.get("applied"):
        parts.append(
            f"<p><i>Redacted export (policy {esc(str(redaction.get('policy', '')))}): "
            "local source paths masked.</i></p>"
        )
    if payload.get("record_type") == "program":
        parts.append(f"<p>{esc(str(payload.get('summary', '')))}</p>")
        parts.append("<h2>Table of contents</h2>")
        sections = payload.get("sections", [])
        if sections:
            parts.append("<ol>")
            for i, s in enumerate(sections, start=1):
                anchor = _section_anchor(s, i)
                letter = _section_letter(s)
                label = letter if letter else str(s.get("sequence") or "-")
                state = str(s.get("completion_state") or "-")
                entry = f"{label}. {s.get('title', '')}"
                parts.append(
                    f'<li><a href="#{anchor}"><b>{esc(entry)}</b></a> — [{esc(state)}]</li>'
                )
            parts.append("</ol>")
        else:
            parts.append("<p>No sections recorded.</p>")
        parts.append("<h2>Sections</h2><ol>")
        for i, s in enumerate(sections, start=1):
            anchor = _section_anchor(s, i)
            title = str(s.get("title", ""))
            state = str(s.get("completion_state", ""))
            source = str(s.get("source_reference") or "")
            content = str(s.get("content", ""))
            parts.append(
                f'<li id="{anchor}"><b>{esc(title)}</b> [{esc(state)}]'
                + (f" <i>source: {esc(source)}</i>" if source else "")
                + f"<p>{esc(content)}</p></li>"
            )
        parts.append("</ol><h2>Planned targets</h2>")
        targets = payload.get("targets", [])
        if targets:
            head = "".join(f"<th>{esc(label)}</th>" for _key, label in _TARGET_COLUMNS)
            parts.append(f"<table><tr><th>#</th>{head}</tr>")
            for t in targets:
                cells = "".join(
                    f"<td>{esc(str(t.get(key) if t.get(key) is not None else '-'))}</td>"
                    for key, _label in _TARGET_COLUMNS
                )
                parts.append(f"<tr><td>{esc(str(t.get('sequence', '')))}</td>{cells}</tr>")
            parts.append("</table>")
        else:
            parts.append("<p>No planned targets recorded.</p>")
    else:
        parts.append(f"<p>{esc(str(payload.get('description', '')))}</p>")
        link = payload.get("program_link", {})
        parts.append(
            f"<p>Program link: {esc(str(link.get('status', 'NONE')))}"
            + (
                f" (Program revision {esc(str(link.get('program_revision_id', '')))})"
                if link.get("program_revision_id")
                else ""
            )
            + "</p>"
        )
        parts.append("<h2>Steps</h2><ol>")
        for s in payload.get("steps", []):
            hold = " <b>[HOLD POINT]</b>" if s.get("hold_point") else ""
            state = (
                f" [{esc(str(s.get('completion_state', '')))}]" if s.get("completion_state") else ""
            )
            parts.append(f"<li><b>{esc(str(s.get('title', '')))}</b>{hold}{state}")
            if s.get("instructions"):
                parts.append(f"<p>{esc(str(s.get('instructions')))}</p>")
            if s.get("responsible_role"):
                parts.append(f"<p>Responsible: {esc(str(s.get('responsible_role')))}</p>")
            if s.get("acceptance_criteria"):
                parts.append(f"<p>Acceptance: {esc(str(s.get('acceptance_criteria')))}</p>")
            if s.get("source_reference"):
                parts.append(f"<p><i>source: {esc(str(s.get('source_reference')))}</i></p>")
            parts.append("</li>")
        parts.append("</ol>")
    parts.append("<h2>Source register</h2>")
    register = payload.get("source_register") or []
    if register:
        parts.append("<ol>")
        for entry in register:
            source = str(entry.get("source_reference") or "")
            provenance = _provenance_label(entry.get("provenance"))
            detail = f" — <i>source: {esc(source)}</i>" if source else ""
            if provenance:
                detail += f" <i>provenance: {esc(provenance)}</i>"
            parts.append(
                f"<li><b>{esc(str(entry.get('kind', '')))}</b>: "
                f"{esc(str(entry.get('label', '')))}{detail}</li>"
            )
        parts.append("</ol>")
    else:
        parts.append("<p>No external sources recorded.</p>")
    parts.append(f"<p><small>{esc(str(payload.get('attribution_notice', '')))}</small></p>")
    parts.append("</body></html>")
    return "".join(parts)


def _render_docx(payload: dict[str, Any], path: Path) -> None:
    from docx import Document  # python-docx, pinned in constraints
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    doc = Document()
    for style_name in ("Normal",):
        style = doc.styles[style_name]
        style.font.name = "Calibri"
        style.font.size = Pt(10.5)
    status = str(payload.get("status", "")).upper()
    watermark = _WATERMARK if status != "APPROVED" else "APPROVED"

    # Cover / document control
    doc.add_heading(str(payload.get("title", "")), level=0)
    notice = doc.add_paragraph()
    run = notice.add_run(watermark)
    run.bold = True
    run.font.color.rgb = (
        RGBColor(0xB0, 0x00, 0x00) if status != "APPROVED" else RGBColor(0x00, 0x60, 0x00)
    )
    doc.add_paragraph(str(payload.get("export_notice", "")))
    control = doc.add_table(rows=0, cols=2)
    control.style = "Table Grid"
    for key, label in (
        ("id", "Record ID"),
        ("code", "Code"),
        ("revision", "Revision"),
        ("revision_label", "Revision label"),
        ("status", "Status"),
        ("is_current", "Current"),
        ("well_id", "Well ID"),
        ("author", "Prepared by"),
        ("reviewer", "Checked by"),
        ("approver", "Approved by"),
        ("approved_at", "Approved at"),
        ("status_note", "Decision note"),
    ):
        row = control.add_row().cells
        row[0].text = label
        row[1].text = str(payload.get(key, "") or "-")
    redaction = payload.get("redaction", {})
    if redaction.get("applied"):
        doc.add_paragraph(
            f"Redacted export (policy {redaction.get('policy', '')}): local source paths masked."
        )
    # Cover page: the control block above closes it; the record body starts on a new page.
    doc.add_page_break()

    if payload.get("record_type") == "program":
        # PR #10: required table of contents — lettered sections with explicit state.
        doc.add_heading("Table of contents", level=1)
        toc = _toc_entries(payload)
        if toc:
            for entry in toc:
                doc.add_paragraph(entry)
        else:
            doc.add_paragraph("No sections recorded.")
        doc.add_page_break()
        doc.add_heading("Summary", level=1)
        doc.add_paragraph(str(payload.get("summary", "")))
        doc.add_heading("Sections", level=1)
        for s in payload.get("sections", []):
            # PR #10: A, D, J and Q start a new page (when the letter is available).
            if _section_letter(s) in _PAGE_BREAK_LETTERS:
                doc.add_page_break()
            doc.add_heading(f"{s.get('sequence')}. {s.get('title')}", level=2)
            doc.add_paragraph(f"State: {s.get('completion_state')}")
            if s.get("source_reference"):
                doc.add_paragraph(f"Source: {s.get('source_reference')}")
            doc.add_paragraph(str(s.get("content", "")))
        doc.add_heading("Planned targets", level=1)
        targets = payload.get("targets", [])
        if targets:
            table = doc.add_table(rows=1, cols=1 + len(_TARGET_COLUMNS))
            table.style = "Table Grid"
            header = table.rows[0].cells
            header[0].text = "#"
            for i, (_key, label) in enumerate(_TARGET_COLUMNS, start=1):
                header[i].text = label
            for t in targets:
                cells = table.add_row().cells
                cells[0].text = str(t.get("sequence", ""))
                for i, (key, _label) in enumerate(_TARGET_COLUMNS, start=1):
                    value = t.get(key)
                    cells[i].text = str(value) if value is not None else "-"
        else:
            doc.add_paragraph("No planned targets recorded.")
    else:
        doc.add_heading("Description", level=1)
        doc.add_paragraph(str(payload.get("description", "")))
        link = payload.get("program_link", {})
        doc.add_paragraph(f"Program link status: {link.get('status', 'NONE')}")
        doc.add_heading("Steps", level=1)
        for s in payload.get("steps", []):
            title = f"{s.get('sequence')}. {s.get('title')}"
            if s.get("hold_point"):
                title += " [HOLD POINT]"
            doc.add_heading(title, level=2)
            if s.get("completion_state"):
                doc.add_paragraph(f"State: {s.get('completion_state')}")
            if s.get("instructions"):
                doc.add_paragraph(str(s.get("instructions")))
            if s.get("responsible_role"):
                doc.add_paragraph(f"Responsible: {s.get('responsible_role')}")
            if s.get("acceptance_criteria"):
                doc.add_paragraph(f"Acceptance: {s.get('acceptance_criteria')}")
            if s.get("source_reference"):
                doc.add_paragraph(f"Source: {s.get('source_reference')}")
    is_program = payload.get("record_type") == "program"
    if is_program:
        # PR #10 appendices: source register, revision history, approval blocks and
        # outstanding owner decisions (Procedure keeps the plain register section).
        doc.add_heading("Appendices", level=1)
    doc.add_heading("Source register", level=2 if is_program else 1)
    register = payload.get("source_register") or []
    if register:
        table = doc.add_table(rows=1, cols=3)
        table.style = "Table Grid"
        header = table.rows[0].cells
        header[0].text = "Kind"
        header[1].text = "Subject"
        header[2].text = "Source"
        for entry in register:
            cells = table.add_row().cells
            cells[0].text = str(entry.get("kind", ""))
            cells[1].text = str(entry.get("label", ""))
            source = str(entry.get("source_reference") or "")
            provenance = _provenance_label(entry.get("provenance"))
            cells[2].text = " | ".join(part for part in (source, provenance) if part) or "-"
    else:
        doc.add_paragraph("No external sources recorded.")
    if is_program:
        doc.add_heading("Revision history", level=2)
        history = payload.get("revision_history") or []
        if history:
            for row in history:
                marker = " (current)" if row.get("is_current") else ""
                label = f" ({row.get('revision_label')})" if row.get("revision_label") else ""
                doc.add_paragraph(
                    f"Revision {row.get('revision')}{label} — {row.get('status')}{marker}"
                )
        else:
            doc.add_paragraph("No revision rows recorded for this code.")
        doc.add_heading("Approval blocks", level=2)
        status_up = str(payload.get("status", "")).upper()
        attribution = "(declared attribution, not authentication)"
        doc.add_paragraph(
            f"Prepared by: {payload.get('author') or payload.get('created_by') or '-'} "
            f"{attribution}"
        )
        doc.add_paragraph(f"Checked by: {payload.get('reviewer') or '-'} {attribution}")
        if status_up == "APPROVED":
            doc.add_paragraph(
                f"Approved by: {payload.get('approver') or '-'} at "
                f"{payload.get('approved_at') or '-'} {attribution}"
            )
        else:
            doc.add_paragraph(f"Approved by: not recorded (status: {status_up or 'UNKNOWN'})")
        doc.add_paragraph(f"Decision note: {payload.get('status_note') or '-'}")
        doc.add_heading("Outstanding owner decisions", level=2)
        for line in _outstanding_owner_decisions(payload):
            doc.add_paragraph(line)
    doc.add_heading("Attribution notice", level=1)
    notice_para = doc.add_paragraph(str(payload.get("attribution_notice", "")))
    notice_para.alignment = WD_ALIGN_PARAGRAPH.LEFT
    doc.save(str(path))


_PDF_PAGE_W, _PDF_PAGE_H = 595, 842  # A4 points
_PDF_MARGIN = 56
_PDF_LINE = 13


def _pdf_cover_lines(payload: dict[str, Any]) -> list[str]:
    """Cover page flow: controlled title, code, revision, status, identity, approval."""
    status = str(payload.get("status", "")).upper()
    watermark = _WATERMARK if status != "APPROVED" else "APPROVED"
    revision = payload.get("revision")
    revision_label = payload.get("revision_label")
    lines: list[str] = [
        str(payload.get("title", "")),
        "",
        f"Code: {payload.get('code') or '-'}",
        f"Revision: {revision if revision is not None else '-'}"
        + (f" ({revision_label})" if revision_label else ""),
        f"Status: {status or '-'}",
        f"Well: {payload.get('well_id') or '-'}",
        f"Prepared by: {payload.get('author') or payload.get('created_by') or '-'}",
        "",
        watermark,
        "",
        str(payload.get("export_notice", "")),
        "",
    ]
    if status == "APPROVED":
        lines += [
            f"Approved by {payload.get('approver') or '-'} at "
            f"{payload.get('approved_at') or '-'} (declared attribution, not authentication)",
            "",
        ]
    if payload.get("record_type") == "procedure":
        link = payload.get("program_link", {})
        lines += [
            f"Linked Program revision: {link.get('program_revision_id') or '-'}",
            "",
        ]
    lines.append(str(payload.get("attribution_notice", "")))
    return lines


def _pdf_toc_lines(payload: dict[str, Any]) -> list[str]:
    """Table-of-contents page flow: lettered sections with explicit stored state."""
    lines = ["Table of contents:", ""]
    entries = _toc_entries(payload)
    if not entries:
        lines.append("  No sections recorded.")
    for entry in entries:
        lines.append(f"  {entry}")
    lines.append("")
    return lines


def _pdf_flow_lines(payload: dict[str, Any], *, include_header: bool = True) -> list[str]:
    """Build the full logical line flow for the PDF; pagination happens at render time.

    ``include_header=False`` skips the title/watermark/notice block that the cover page
    already carries, so the body starts directly with the record content.
    """
    status = str(payload.get("status", "")).upper()
    watermark = _WATERMARK if status != "APPROVED" else "APPROVED"
    lines: list[str] = []
    if include_header:
        lines += [
            f"{payload.get('title', '')}",
            "",
            watermark,
            "",
            str(payload.get("export_notice", "")),
            "",
        ]
    redaction = payload.get("redaction", {})
    if redaction.get("applied"):
        lines += [
            f"Redacted export (policy {redaction.get('policy', '')}): local source paths masked.",
            "",
        ]
    if payload.get("record_type") == "program":
        lines += [str(payload.get("summary", "")), "", "Sections:"]
        for s in payload.get("sections", []):
            # PR #10: A, D, J and Q start a new page (when the letter is available).
            if _section_letter(s) in _PAGE_BREAK_LETTERS:
                lines.append(_PAGE_BREAK_SENTINEL)
            lines.append(f"  {s.get('sequence')}. {s.get('title')} [{s.get('completion_state')}]")
            if s.get("source_reference"):
                lines.append(f"     source: {s.get('source_reference')}")
            content = str(s.get("content", ""))
            if content:
                lines.append(f"     {content}")
        lines += ["", "Planned targets:"]
        for t in payload.get("targets", []):
            lines.append(
                f"  {t.get('sequence')}. {t.get('name')}: "
                f"hole {t.get('hole_size_in') if t.get('hole_size_in') is not None else '-'} in; "
                f"depth {_fmt(t.get('planned_depth_md_value'), t.get('planned_depth_md_unit'))}; "
                f"duration {t.get('planned_duration_days') if t.get('planned_duration_days') is not None else '-'} d; "
                f"mud {_fmt(t.get('planned_mud_weight_value'), t.get('planned_mud_weight_unit'))}; "
                f"NPT {t.get('planned_npt_hours') if t.get('planned_npt_hours') is not None else '-'} h; "
                f"cost {_fmt(t.get('planned_cost_value'), t.get('planned_cost_unit'))}"
            )
            if t.get("formation_top"):
                lines.append(f"     formation top: {t.get('formation_top')}")
            if t.get("casing_program"):
                lines.append(f"     casing: {t.get('casing_program')}")
    else:
        lines += [str(payload.get("description", ""))]
        link = payload.get("program_link", {})
        lines.append(f"Program link status: {link.get('status', 'NONE')}")
        if link.get("program_revision_id"):
            lines.append(f"Linked Program revision: {link.get('program_revision_id')}")
        lines += ["", "Steps:"]
        for s in payload.get("steps", []):
            hold = " [HOLD POINT]" if s.get("hold_point") else ""
            state = f" [{s.get('completion_state')}]" if s.get("completion_state") else ""
            lines.append(f"  {s.get('sequence')}. {s.get('title')}{hold}{state}")
            for label, key in (
                ("instructions", "instructions"),
                ("responsible", "responsible_role"),
                ("equipment", "equipment"),
                ("preconditions", "preconditions"),
                ("expected", "expected_result"),
                ("acceptance", "acceptance_criteria"),
                ("evidence", "evidence_required"),
                ("safety", "safety_controls"),
                ("contingency", "contingency"),
                ("source", "source_reference"),
            ):
                if s.get(key):
                    lines.append(f"     {label}: {s.get(key)}")
    is_program = payload.get("record_type") == "program"
    if is_program:
        # PR #10 appendices: source register, revision history, approval blocks and
        # outstanding owner decisions (Procedure keeps the plain register section).
        lines += ["", "Appendices:", "", "Source register:"]
    else:
        lines += ["", "Source register:"]
    register = payload.get("source_register") or []
    if not register:
        lines.append("  No external sources recorded.")
    for entry in register:
        lines.append(f"  - {entry.get('kind', '')}: {entry.get('label', '')}")
        if entry.get("source_reference"):
            lines.append(f"    source: {entry['source_reference']}")
        provenance = _provenance_label(entry.get("provenance"))
        if provenance:
            lines.append(f"    provenance: {provenance}")
    if is_program:
        lines += ["", "Revision history:"]
        history = payload.get("revision_history") or []
        if not history:
            lines.append("  No revision rows recorded for this code.")
        for row in history:
            marker = " (current)" if row.get("is_current") else ""
            label = f" ({row.get('revision_label')})" if row.get("revision_label") else ""
            lines.append(f"  Revision {row.get('revision')}{label} — {row.get('status')}{marker}")
        lines += ["", "Approval blocks:"]
        status_up = str(payload.get("status", "")).upper()
        attribution = "declared attribution, not authentication"
        lines.append(
            "  Prepared by: "
            f"{payload.get('author') or payload.get('created_by') or '-'} ({attribution})"
        )
        lines.append(f"  Checked by: {payload.get('reviewer') or '-'} ({attribution})")
        if status_up == "APPROVED":
            lines.append(
                f"  Approved by: {payload.get('approver') or '-'} at "
                f"{payload.get('approved_at') or '-'} ({attribution})"
            )
        else:
            lines.append(f"  Approved by: not recorded (status: {status_up or 'UNKNOWN'})")
        lines.append(f"  Decision note: {payload.get('status_note') or '-'}")
        lines += ["", "Outstanding owner decisions:"]
        for decision in _outstanding_owner_decisions(payload):
            lines.append(f"  {decision}")
    lines += ["", str(payload.get("attribution_notice", ""))]
    return lines


def _wrap(text: str, width: int) -> list[str]:
    words = str(text).split()
    if not words:
        return [""]
    out: list[str] = []
    current = words[0]
    for word in words[1:]:
        if len(current) + 1 + len(word) > width:
            out.append(current)
            current = word
        else:
            current += " " + word
    out.append(current)
    return out


def _render_pdf(payload: dict[str, Any], path: Path) -> None:
    import pymupdf  # pinned in constraints

    status = str(payload.get("status", "")).upper()
    watermark = _WATERMARK if status != "APPROVED" else "APPROVED"
    doc = pymupdf.open()
    char_width = 5.0  # approx for 9pt helv
    max_chars = int((_PDF_PAGE_W - 2 * _PDF_MARGIN) / char_width)

    def new_page(page_number: int) -> pymupdf.Page:
        page = doc.new_page(width=_PDF_PAGE_W, height=_PDF_PAGE_H)
        # Header
        page.insert_text(
            (_PDF_MARGIN, 30),
            f"{payload.get('title', '')} — Rev {payload.get('revision', '')}",
            fontsize=8,
            fontname="helv",
        )
        # Footer with page number
        page.insert_text(
            (_PDF_MARGIN, _PDF_PAGE_H - 24),
            f"Page {page_number} — {watermark}",
            fontsize=8,
            fontname="helv",
        )
        # Watermark diagonal
        page.insert_textbox(
            pymupdf.Rect(0, _PDF_PAGE_H / 2 - 20, _PDF_PAGE_W, _PDF_PAGE_H / 2 + 20),
            watermark,
            fontsize=28,
            fontname="hebo",
            align=1,
            color=(0.85, 0.6, 0.6) if status != "APPROVED" else (0.6, 0.8, 0.6),
        )
        return page

    page_number = 1
    page = new_page(page_number)
    y = _PDF_MARGIN

    def place(lines: list[str]) -> None:
        nonlocal page, page_number, y
        for raw in lines:
            if raw == _PAGE_BREAK_SENTINEL:
                page_number += 1
                page = new_page(page_number)
                y = _PDF_MARGIN
                continue
            for line in _wrap(raw, max_chars):
                if y > _PDF_PAGE_H - _PDF_MARGIN:
                    page_number += 1
                    page = new_page(page_number)
                    y = _PDF_MARGIN
                page.insert_text((_PDF_MARGIN, y), line, fontsize=9, fontname="helv")
                y += _PDF_LINE

    # Cover page first, then (programs) the table of contents, then the record body;
    # each of those always starts on a fresh page.
    place(_pdf_cover_lines(payload))
    page_number += 1
    page = new_page(page_number)
    y = _PDF_MARGIN
    if payload.get("record_type") == "program":
        place(_pdf_toc_lines(payload))
        page_number += 1
        page = new_page(page_number)
        y = _PDF_MARGIN
    place(_pdf_flow_lines(payload, include_header=False))
    doc.save(str(path))
    doc.close()


def _write_all(fd: int, data: bytes) -> None:
    """Write the complete buffer, looping until every byte is written."""
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        view = view[written:]


def _rename_noreplace(src: Path, dst: Path) -> bool:
    """Atomically move ``src`` to ``dst`` without ever replacing an existing entry.

    Linux: ``renameat2`` with ``RENAME_NOREPLACE`` (fails with EEXIST if dst exists).
    Windows: ``os.rename`` already fails atomically when dst exists.
    Returns False when the platform offers no atomic no-replace rename.
    """
    if os.name == "nt":
        try:
            src.rename(dst)
            return True
        except FileExistsError:
            raise ValidationError(
                "refusing to overwrite an existing export (no-clobber)", path=str(dst)
            ) from None
        except OSError:
            return False
    if sys.platform.startswith("linux"):
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        renameat2 = getattr(libc, "renameat2", None)
        if renameat2 is None:
            return False
        AT_FDCWD = -100
        RENAME_NOREPLACE = 1
        renameat2.restype = ctypes.c_int
        renameat2.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        ]
        result = renameat2(AT_FDCWD, os.fsencode(src), AT_FDCWD, os.fsencode(dst), RENAME_NOREPLACE)
        if result == 0:
            return True
        err = ctypes.get_errno()
        if err == errno.EEXIST:
            raise ValidationError(
                "refusing to overwrite an existing export (no-clobber)", path=str(dst)
            ) from None
        return False
    return False


def _publish_atomic(tmp: Path, target: Path) -> None:
    """Publish ``tmp`` at ``target`` without ever replacing an existing file.

    Preferred path: create a hard link at the destination - ``os.link`` fails atomically
    with EEXIST if anything (file, symlink, directory) already occupies the path. When hard
    links are unsupported, fall back to an atomic no-replace rename (renameat2
    RENAME_NOREPLACE on Linux, os.rename on Windows). The content is always fully written
    to ``tmp`` BEFORE publication, so no partially written file can ever become visible at
    the destination. If no atomic no-replace mechanism exists, fail closed instead of
    publishing into the destination directly.
    """
    try:
        os.link(tmp, target)
    except OSError as exc:
        if exc.errno == errno.EEXIST:
            raise ValidationError(
                "refusing to overwrite an existing export (no-clobber)", path=str(target)
            ) from exc
        if exc.errno not in (errno.EPERM, errno.EXDEV, errno.ENOSYS, errno.EOPNOTSUPP):
            raise
        if not _rename_noreplace(tmp, target):
            raise ValidationError(
                "atomic no-clobber publication is unavailable on this filesystem; "
                "refusing to expose a possibly partial export",
                path=str(target),
            ) from exc
    finally:
        tmp.unlink(missing_ok=True)


def export_record(
    service: Any,
    kind: str,
    record_id: str,
    *,
    fmt: str,
    out_path: str | Path,
    redact: bool = False,
) -> dict[str, Any]:
    """Export one exact revision to ``fmt`` at ``out_path``.

    Read-only against the workspace; race-safe no-clobber atomic publication; full fidelity
    by default with opt-in source-path redaction.
    """
    fmt = str(fmt).strip().lower()
    if fmt not in FORMATS:
        raise ValidationError("unsupported export format", allowed=list(FORMATS), got=fmt)
    payload = _record_payload(service, kind, record_id, redact=bool(redact))
    target = Path(out_path)
    if target.exists() or target.is_symlink():
        raise ValidationError(
            "refusing to overwrite an existing export (no-clobber)", path=str(target)
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    suffix = {"json": ".json", "html": ".html", "docx": ".docx", "pdf": ".pdf"}[fmt]
    if target.suffix.lower() != suffix:
        target = target.with_suffix(suffix)
        if target.exists() or target.is_symlink():
            raise ValidationError(
                "refusing to overwrite an existing export (no-clobber)", path=str(target)
            )
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".export-", suffix=suffix)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        if fmt == "json":
            tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n")
        elif fmt == "html":
            tmp.write_text(_render_html(payload))
        elif fmt == "docx":
            _render_docx(payload, tmp)
        else:
            _render_pdf(payload, tmp)
        _publish_atomic(tmp, target)
    except Exception:
        # Cleanup-only handler: remove the partial temp file, then re-raise unchanged.
        tmp.unlink(missing_ok=True)
        raise
    return {
        "record_type": kind,
        "record_id": record_id,
        "format": fmt,
        "path": str(target),
        "status": payload.get("status"),
        "revision": payload.get("revision"),
        "watermarked_draft": str(payload.get("status", "")).upper() != "APPROVED",
        "redacted": bool(payload.get("redaction", {}).get("applied")),
        "redaction_policy": payload.get("redaction", {}).get("policy"),
        "bytes": target.stat().st_size,
    }
