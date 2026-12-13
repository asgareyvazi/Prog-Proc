"""Service-level authoring workflows for Programs and Procedures.

These methods are a deliberately conservative public authoring boundary over the existing
revisioned engineering records. They provide structured section/step persistence and lifecycle
preconditions; they do not assess engineering adequacy, authenticate the actor strings, or enable
unapproved calculations.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.enums import ProcedureLifecycle, ProgramLifecycle
from ..core.errors import ValidationError
from ..database.audit import AuditLog
from ..database.models import (
    AuditEvent,
    Document,
    DocumentVersion,
    DrillingProgram,
    ProcedureRecord,
    ProcedureStep,
    ProgramSection,
    ProgramTarget,
)
from .repository import EngineeringRepository

_TARGET_PARAMETER_FIELDS_BY_FAMILY: dict[str, tuple[tuple[str, str], ...]] = {
    "casing_running": (
        ("hole_size_in", "in"),
        ("casing_program", "as entered"),
        ("formation_top", "as entered"),
        ("planned_depth_md_value", "planned_depth_md_unit"),
    ),
    "mud_preparation_treatment": (
        ("planned_mud_weight_value", "planned_mud_weight_unit"),
        ("planned_depth_md_value", "planned_depth_md_unit"),
    ),
    "survey_mwd": (("planned_depth_md_value", "planned_depth_md_unit"),),
    "cementing": (
        ("hole_size_in", "in"),
        ("casing_program", "as entered"),
        ("planned_depth_md_value", "planned_depth_md_unit"),
    ),
}


_EXECUTION_EVIDENCE_ID_FIELDS = (
    "source_reference",
    "evidence_id",
    "document_id",
    "document_version_id",
    "source_id",
    "artifact_id",
)
_MAX_EXECUTION_EVIDENCE_ITEMS = 50
_MAX_EXECUTION_EVIDENCE_BYTES = 65536


def _validate_execution_evidence(evidence: Any, session: Session) -> list[dict[str, Any]]:
    """Validate and snapshot evidence references while preserving all supplied fields."""
    if evidence is None:
        return []
    if not isinstance(evidence, list):
        raise ValidationError("execution evidence must be a JSON array of reference objects")
    if len(evidence) > _MAX_EXECUTION_EVIDENCE_ITEMS:
        raise ValidationError(
            "execution evidence may contain at most 50 references",
            maximum=_MAX_EXECUTION_EVIDENCE_ITEMS,
        )
    normalized: list[dict[str, Any]] = []
    total_bytes = 0
    for index, item in enumerate(evidence):
        if not isinstance(item, dict) or not item:
            raise ValidationError(
                "each execution evidence entry must be a non-empty reference object",
                evidence_index=index,
            )
        if not any(
            isinstance(item.get(field), str) and item[field].strip()
            for field in _EXECUTION_EVIDENCE_ID_FIELDS
        ):
            raise ValidationError(
                "each execution evidence object must identify a source, evidence, or document",
                evidence_index=index,
                required_any_of=list(_EXECUTION_EVIDENCE_ID_FIELDS),
            )
        if "locator" in item and (
            not isinstance(item["locator"], dict)
            or not any(value not in (None, "", [], {}) for value in item["locator"].values())
        ):
            raise ValidationError(
                "an evidence locator, when supplied, must be an object with at least one location value",
                evidence_index=index,
            )
        document_id = item.get("document_id")
        version_id = item.get("document_version_id")
        if document_id is not None and not isinstance(document_id, str):
            raise ValidationError(
                "document_id evidence references must be strings", evidence_index=index
            )
        if version_id is not None and not isinstance(version_id, str):
            raise ValidationError(
                "document_version_id evidence references must be strings", evidence_index=index
            )
        if version_id:
            version = session.get(DocumentVersion, version_id)
            if version is None:
                raise ValidationError(
                    "execution evidence references an unknown document version",
                    evidence_index=index,
                    document_version_id=version_id,
                )
            if document_id and version.document_id != document_id:
                raise ValidationError(
                    "document_id does not match the referenced document version",
                    evidence_index=index,
                    document_id=document_id,
                    document_version_id=version_id,
                )
        elif document_id and session.get(Document, document_id) is None:
            raise ValidationError(
                "execution evidence references an unknown registered document",
                evidence_index=index,
                document_id=document_id,
            )
        sha256 = item.get("sha256")
        if sha256 is not None and (
            not isinstance(sha256, str)
            or len(sha256) != 64
            or any(character not in "0123456789abcdefABCDEF" for character in sha256)
        ):
            raise ValidationError(
                "evidence sha256 must be a 64-character hexadecimal digest", evidence_index=index
            )
        try:
            encoded = json.dumps(item, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                "execution evidence must contain only finite JSON values",
                evidence_index=index,
            ) from exc
        total_bytes += len(encoded.encode("utf-8"))
        if total_bytes > _MAX_EXECUTION_EVIDENCE_BYTES:
            raise ValidationError(
                "execution evidence exceeds the 64 KiB total limit",
                maximum_bytes=_MAX_EXECUTION_EVIDENCE_BYTES,
            )
        # Round-trip to create a detached JSON snapshot; unknown application metadata is kept.
        normalized.append(json.loads(encoded))
    return normalized


def _target_source_references(target: ProgramTarget) -> list[dict[str, Any]]:
    """Return every source/provenance entry for a target without first-source truncation."""
    return [dict(entry) for entry in target.provenance or [] if isinstance(entry, dict)]


def _target_section_association(
    target: ProgramTarget, sections: list[ProgramSection]
) -> tuple[ProgramSection | None, str]:
    """Resolve only a valid, exact target association against this Program revision."""
    attributes = target.attributes if isinstance(target.attributes, dict) else {}
    section_id = attributes.get("program_section_id")
    section_key = attributes.get("program_section_key")
    if section_id is None and section_key is None:
        return (
            None,
            "No exact attributes.program_section_id or attributes.program_section_key association.",
        )
    by_id = next((row for row in sections if row.id == section_id), None) if section_id else None
    if section_id is not None and by_id is None:
        return (
            None,
            "program_section_id does not identify a section in this exact Program revision.",
        )
    by_key = None
    if section_key is not None:
        matches = [row for row in sections if row.section_key == section_key]
        if len(matches) != 1:
            return (
                None,
                "program_section_key does not identify exactly one section in this exact Program revision.",
            )
        by_key = matches[0]
    if by_id is not None and by_key is not None and by_id.id != by_key.id:
        return None, "program_section_id and program_section_key identify different sections."
    return by_id or by_key, ""


def _procedure_target_values(target: ProgramTarget, family_key: str) -> list[tuple[str, Any, str]]:
    """Expose only explicit target fields understood by this procedure family.

    A Program target is associated to a section only through the exact ID/key metadata checked
    by the caller; this helper does not infer a match from labels or sequence numbers.
    """
    values: list[tuple[str, Any, str]] = []
    for field, unit_spec in _TARGET_PARAMETER_FIELDS_BY_FAMILY.get(family_key, ()):
        value = getattr(target, field, None)
        if value is None or value == "":
            continue
        unit = getattr(target, unit_spec, None) if unit_spec.endswith("_unit") else unit_spec
        if not unit:
            continue
        values.append((field, value, str(unit)))
    return values


class EngineeringAuthoringService:
    """Single domain service for source-entered Program and Procedure drafts."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.repository = EngineeringRepository(session)

    @staticmethod
    def _token(row: Any) -> str:
        stamp = row.updated_at
        if isinstance(stamp, datetime):
            normalized = (
                stamp.replace(tzinfo=UTC) if stamp.tzinfo is None else stamp.astimezone(UTC)
            )
            return normalized.isoformat()
        return str(stamp)

    @staticmethod
    def _audit_timestamp(moment: datetime) -> str:
        normalized = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
        return normalized.isoformat()

    @staticmethod
    def _touch(row: Any) -> None:
        """Advance the optimistic-concurrency token even when the wall clock does not."""
        now = datetime.now(UTC)
        previous = row.updated_at
        if isinstance(previous, datetime):
            normalized = (
                previous.replace(tzinfo=UTC)
                if previous.tzinfo is None
                else previous.astimezone(UTC)
            )
            if now <= normalized:
                now = normalized + timedelta(microseconds=1)
        row.updated_at = now

    def _require_fresh(self, row: Any, expected_updated_at: str) -> None:
        if not expected_updated_at:
            raise ValidationError("a mutation requires --expected-updated-at from the latest show")
        actual = self._token(row)
        if actual != str(expected_updated_at):
            raise ValidationError(
                "stale engineering revision; reload it before editing",
                expected_updated_at=expected_updated_at,
                actual_updated_at=actual,
            )

    @staticmethod
    def _append_status_note(row: Any, label: str, note: str) -> None:
        prior = str(getattr(row, "status_note", "") or "").strip()
        addition = f"{label}: {note.strip()}"
        row.status_note = f"{prior}\n{addition}" if prior else addition

    @staticmethod
    def _require_sequence(fields: dict[str, Any], label: str) -> None:
        sequence = fields.get("sequence")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            raise ValidationError(f"{label} sequence must be a positive JSON integer")

    @staticmethod
    def _require_text_fields(
        fields: dict[str, Any], required: set[str], optional: set[str], label: str
    ) -> None:
        for key in required:
            if not isinstance(fields.get(key), str) or not fields[key].strip():
                raise ValidationError(f"{label} requires non-empty string field {key!r}")
        for key in optional:
            if key in fields and fields[key] is not None and not isinstance(fields[key], str):
                raise ValidationError(f"{label} field {key!r} must be a string or null")

    @staticmethod
    def _require_parameters(value: Any, label: str) -> None:
        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            raise ValidationError(f"{label} must be an array of objects")
        allowed = {"name", "value", "unit", "source_reference", "provenance"}
        for parameter in value:
            if set(parameter) - allowed:
                raise ValidationError(f"{label} entry has unknown keys")
            if (
                not all(
                    isinstance(parameter.get(key), str) and parameter[key].strip()
                    for key in ("name", "unit")
                )
                or "value" not in parameter
            ):
                raise ValidationError(
                    f"each {label} entry requires an explicit name, value, and unit"
                )
            if (
                "source_reference" in parameter
                and parameter["source_reference"] is not None
                and not isinstance(parameter["source_reference"], str)
            ):
                raise ValidationError(f"{label} source_reference must be a string or null")
            if "provenance" in parameter and (
                not isinstance(parameter["provenance"], list)
                or any(not isinstance(item, dict) for item in parameter["provenance"])
            ):
                raise ValidationError(f"{label} provenance must be an array of objects")

    @staticmethod
    def _require_draft(row: Any, kind: str) -> None:
        if not row.is_current or str(row.status) != "DRAFT":
            raise ValidationError(f"{kind} authoring is allowed only on the current DRAFT revision")

    def update_record_content(
        self, kind: str, record_id: str, *, expected_updated_at: str, changes: dict[str, Any]
    ) -> Any:
        record_kind = str(kind).strip().lower()
        if record_kind == "program":
            row = self.repository.get_program(record_id)
            allowed = {"title", "summary"}
        elif record_kind == "procedure":
            row = self.repository.get_procedure(record_id)
            allowed = {"title", "procedure_type", "description", "source_reference"}
        else:
            raise ValidationError("record_type must be 'program' or 'procedure'")
        self._require_fresh(row, expected_updated_at)
        self._require_draft(row, record_kind.title())
        unknown = sorted(set(changes) - allowed)
        if unknown:
            raise ValidationError(
                "unknown record content field(s)", fields=unknown, allowed=sorted(allowed)
            )
        for key, value in changes.items():
            if not isinstance(value, str):
                raise ValidationError(f"record content field {key!r} must be a string")
            if key in {"title", "procedure_type"} and not value.strip():
                raise ValidationError(f"record content field {key!r} cannot be empty")
            setattr(row, key, value.strip() if key in {"title", "procedure_type"} else value)
        self._touch(row)
        self.session.flush()
        return row

    def add_program_section(
        self, program_id: str, *, expected_updated_at: str, **fields: Any
    ) -> ProgramSection:
        program = self.repository.get_program(program_id)
        self._require_fresh(program, expected_updated_at)
        self._require_draft(program, "Program")
        if "sequence" not in fields:
            existing = self.repository.list_program_sections(program_id)
            fields["sequence"] = max((item.sequence for item in existing), default=0) + 1
        self._require_sequence(fields, "Program section")
        self._require_text_fields(
            fields,
            {"section_key", "title"},
            {"content", "completion_state", "source_reference", "origin"},
            "Program section",
        )
        if "section_key" in fields:
            from ..core.vocabulary import snake_token

            fields["section_key"] = snake_token(fields["section_key"])
            if not fields["section_key"]:
                raise ValidationError("section_key must be a non-empty stable token")
        if "provenance" in fields and (
            not isinstance(fields["provenance"], list)
            or any(not isinstance(item, dict) for item in fields["provenance"])
        ):
            raise ValidationError("Program section provenance must be an array of objects")
        if "completion_state" in fields:
            allowed_states = {
                "MISSING",
                "DRAFT",
                "SOURCE_PROVIDED",
                "EXTRACTED_UNVERIFIED",
                "NOT_APPLICABLE",
                "OWNER_DECISION_REQUIRED",
            }
            state = str(fields["completion_state"] or "").upper()
            if state not in allowed_states:
                raise ValidationError(
                    "invalid Program section completion_state", allowed=sorted(allowed_states)
                )
            fields["completion_state"] = state
        if (
            str(fields.get("completion_state", "DRAFT")).upper()
            in {
                "NOT_APPLICABLE",
                "SOURCE_PROVIDED",
                "EXTRACTED_UNVERIFIED",
            }
            and not str(fields.get("content") or "").strip()
        ):
            raise ValidationError(
                "this Program section state requires supporting content or a reason"
            )
        section = self.repository.add_program_section(program_id, **fields)
        self._touch(program)
        self.session.flush()
        return section

    def _validate_target_section_attributes(
        self, program_id: str, attributes: dict[str, Any]
    ) -> None:
        """Require an unambiguous explicit section association within one Program revision."""
        section_id = attributes.get("program_section_id")
        section_key = attributes.get("program_section_key")
        if section_id is None and section_key is None:
            return
        sections = self.repository.list_program_sections(program_id)
        by_id = None
        if section_id is not None:
            if not isinstance(section_id, str) or not section_id.strip():
                raise ValidationError("attributes.program_section_id must be non-empty text")
            by_id = next((row for row in sections if row.id == section_id), None)
            if by_id is None:
                raise ValidationError(
                    "attributes.program_section_id must reference a section in this exact Program revision"
                )
        by_key = None
        if section_key is not None:
            if not isinstance(section_key, str) or not section_key.strip():
                raise ValidationError("attributes.program_section_key must be non-empty text")
            matches = [row for row in sections if row.section_key == section_key]
            if len(matches) != 1:
                raise ValidationError(
                    "attributes.program_section_key must identify exactly one section in this exact Program revision",
                    matching_sections=len(matches),
                )
            by_key = matches[0]
        if by_id is not None and by_key is not None and by_id.id != by_key.id:
            raise ValidationError(
                "attributes.program_section_id and program_section_key identify different Program sections"
            )

    def add_program_target(
        self, program_id: str, *, expected_updated_at: str, **fields: Any
    ) -> Any:
        program = self.repository.get_program(program_id)
        self._require_fresh(program, expected_updated_at)
        self._require_draft(program, "Program")
        targets = self.repository.list_targets(program_id)
        fields.setdefault("sequence", max((item.sequence for item in targets), default=0) + 1)
        self._require_sequence(fields, "Program target")
        self._require_text_fields(
            fields,
            set(),
            {
                "name",
                "casing_program",
                "formation_top",
                "planned_depth_md_unit",
                "planned_mud_weight_unit",
                "planned_cost_unit",
                "origin",
            },
            "Program target",
        )
        for collection in ("provenance",):
            if collection in fields and (
                not isinstance(fields[collection], list)
                or any(not isinstance(item, dict) for item in fields[collection])
            ):
                raise ValidationError(f"Program target {collection} must be an array of objects")
        if "attributes" in fields:
            attributes = fields["attributes"]
            if not isinstance(attributes, dict):
                raise ValidationError("Program target attributes must be a JSON object")
            self._validate_target_section_attributes(program.id, attributes)
        for value_key, unit_key in (
            ("planned_depth_md_value", "planned_depth_md_unit"),
            ("planned_mud_weight_value", "planned_mud_weight_unit"),
            ("planned_cost_value", "planned_cost_unit"),
        ):
            if fields.get(value_key) is not None and not str(fields.get(unit_key) or "").strip():
                raise ValidationError(
                    f"{unit_key} must be explicitly supplied with {value_key}; no unit is inferred"
                )
            if fields.get(value_key) is None:
                fields.setdefault(unit_key, "")
        for name in (
            "hole_size_in",
            "planned_depth_md_value",
            "planned_duration_days",
            "planned_mud_weight_value",
            "planned_npt_hours",
            "planned_cost_value",
        ):
            value = fields.get(name)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or not math.isfinite(float(value))
            ):
                raise ValidationError(f"{name} must be a finite explicit JSON number")
            if value is not None and float(value) < 0:
                raise ValidationError(f"{name} cannot be negative")
        if fields.get("hole_size_in") is not None and float(fields["hole_size_in"]) == 0:
            raise ValidationError("hole_size_in must be greater than zero")
        target = self.repository.add_target(program_id, **fields)
        self._touch(program)
        self.session.flush()
        return target

    def update_program_target(
        self, program_id: str, target_id: str, *, expected_updated_at: str, changes: dict[str, Any]
    ) -> Any:
        program = self.repository.get_program(program_id)
        self._require_fresh(program, expected_updated_at)
        self._require_draft(program, "Program")
        target = self.session.get(ProgramTarget, str(target_id))
        if target is None or target.program_id != program.id:
            raise ValidationError("Program target does not belong to this Program revision")
        allowed = {
            "sequence",
            "name",
            "hole_size_in",
            "casing_program",
            "formation_top",
            "planned_depth_md_value",
            "planned_depth_md_unit",
            "planned_duration_days",
            "planned_mud_weight_value",
            "planned_mud_weight_unit",
            "planned_npt_hours",
            "planned_cost_value",
            "planned_cost_unit",
            "provenance",
            "attributes",
        }
        unknown = sorted(set(changes) - allowed)
        if unknown:
            raise ValidationError(
                "unknown Program target field(s)", fields=unknown, allowed=sorted(allowed)
            )
        if "provenance" in changes and (
            not isinstance(changes["provenance"], list)
            or any(not isinstance(item, dict) for item in changes["provenance"])
        ):
            raise ValidationError("Program target provenance must be an array of objects")
        if "attributes" in changes:
            attributes = changes["attributes"]
            if not isinstance(attributes, dict):
                raise ValidationError("Program target attributes must be a JSON object")
            self._validate_target_section_attributes(program.id, attributes)
        self._require_text_fields(
            changes,
            set(),
            {
                "name",
                "casing_program",
                "formation_top",
                "planned_depth_md_unit",
                "planned_mud_weight_unit",
                "planned_cost_unit",
            },
            "Program target",
        )
        if "name" in changes and changes["name"] is None:
            raise ValidationError("Program target name cannot be null")
        if "sequence" in changes:
            self._require_sequence(changes, "Program target")
        for value_key, unit_key in (
            ("planned_depth_md_value", "planned_depth_md_unit"),
            ("planned_mud_weight_value", "planned_mud_weight_unit"),
            ("planned_cost_value", "planned_cost_unit"),
        ):
            effective_value = changes.get(value_key, getattr(target, value_key))
            if value_key in changes and changes[value_key] is None:
                changes.setdefault(unit_key, "")
            elif effective_value is not None:
                unit = changes.get(unit_key, getattr(target, unit_key))
                if value_key in changes and unit_key not in changes:
                    raise ValidationError(
                        f"{unit_key} must be explicitly supplied when {value_key} is set"
                    )
                if not isinstance(unit, str) or not unit.strip():
                    raise ValidationError(
                        f"{unit_key} must be explicit whenever {value_key} is set"
                    )
        for name in (
            "hole_size_in",
            "planned_depth_md_value",
            "planned_duration_days",
            "planned_mud_weight_value",
            "planned_npt_hours",
            "planned_cost_value",
        ):
            value = changes.get(name)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or not math.isfinite(float(value))
                or float(value) < 0
            ):
                raise ValidationError(f"{name} must be a finite, non-negative JSON number")
        if changes.get("hole_size_in", target.hole_size_in) == 0:
            raise ValidationError("hole_size_in must be greater than zero")
        updated, _ = self.repository.update_target(target.id, **changes)
        self._touch(program)
        self.session.flush()
        return updated

    def reorder_program_targets(
        self, program_id: str, *, expected_updated_at: str, ordered_ids: list[str]
    ) -> list[Any]:
        program = self.repository.get_program(program_id)
        self._require_fresh(program, expected_updated_at)
        self._require_draft(program, "Program")
        rows = self.repository.list_targets(program_id)
        if set(ordered_ids) != {row.id for row in rows} or len(ordered_ids) != len(rows):
            raise ValidationError("ordered_ids must list every target exactly once")
        offset = len(rows) + 100
        for row in rows:
            row.sequence += offset
        self.session.flush()
        by_id = {row.id: row for row in rows}
        for sequence, row_id in enumerate(ordered_ids, 1):
            by_id[row_id].sequence = sequence
        self._touch(program)
        self.session.flush()
        return self.repository.list_targets(program_id)

    def update_program_section(
        self, program_id: str, section_id: str, *, expected_updated_at: str, changes: dict[str, Any]
    ) -> ProgramSection:
        program = self.repository.get_program(program_id)
        self._require_fresh(program, expected_updated_at)
        self._require_draft(program, "Program")
        row = self.session.get(ProgramSection, str(section_id))
        if row is None or row.program_id != program.id:
            raise ValidationError("Program section does not belong to this Program revision")
        allowed = {
            "section_key",
            "title",
            "content",
            "completion_state",
            "source_reference",
            "provenance",
        }
        unknown = sorted(set(changes) - allowed)
        if unknown:
            raise ValidationError(
                "unknown Program section field(s)", fields=unknown, allowed=sorted(allowed)
            )
        self._require_text_fields(
            changes,
            set(),
            {"section_key", "title", "content", "source_reference"},
            "Program section",
        )
        if "section_key" in changes:
            from ..core.vocabulary import snake_token

            if not isinstance(changes["section_key"], str):
                raise ValidationError("section_key must be a non-empty stable token")
            changes["section_key"] = snake_token(changes["section_key"])
            if not changes["section_key"]:
                raise ValidationError("section_key must be a non-empty stable token")
        if "title" in changes and not str(changes["title"] or "").strip():
            raise ValidationError("Program section title cannot be empty")
        if "content" in changes and changes["content"] is None:
            raise ValidationError(
                "Program section content must be a string; use an empty string to clear it"
            )
        if "completion_state" in changes:
            allowed_states = {
                "MISSING",
                "DRAFT",
                "SOURCE_PROVIDED",
                "EXTRACTED_UNVERIFIED",
                "NOT_APPLICABLE",
                "OWNER_DECISION_REQUIRED",
            }
            state = str(changes["completion_state"] or "").upper()
            if state not in allowed_states:
                raise ValidationError(
                    "section review/approval state cannot be self-assigned",
                    allowed=sorted(allowed_states),
                )
            changes["completion_state"] = state
        if (
            changes.get("completion_state") == "NOT_APPLICABLE"
            and not str(changes.get("content", row.content) or "").strip()
        ):
            raise ValidationError("NOT_APPLICABLE requires a recorded reason in section content")
        for key, value in changes.items():
            if (
                key in {"title", "content", "source_reference"}
                and value is not None
                and not isinstance(value, str)
            ):
                raise ValidationError(f"Program section field {key!r} must be a string")
            if key == "provenance" and (
                not isinstance(value, list) or any(not isinstance(item, dict) for item in value)
            ):
                raise ValidationError("provenance must be an array of objects")
            setattr(row, key, value)
        if not row.title.strip():
            raise ValidationError("Program section title cannot be empty")
        self._touch(program)
        self.session.flush()
        return row

    def reorder_program_sections(
        self, program_id: str, *, expected_updated_at: str, ordered_ids: list[str]
    ) -> list[ProgramSection]:
        program = self.repository.get_program(program_id)
        self._require_fresh(program, expected_updated_at)
        self._require_draft(program, "Program")
        rows = self.repository.list_program_sections(program_id)
        if set(ordered_ids) != {row.id for row in rows} or len(ordered_ids) != len(rows):
            raise ValidationError("ordered_ids must list every section exactly once")
        offset = len(rows) + 100
        for row in rows:
            row.sequence += offset
        self.session.flush()
        by_id = {row.id: row for row in rows}
        for sequence, row_id in enumerate(ordered_ids, 1):
            by_id[row_id].sequence = sequence
        self._touch(program)
        self.session.flush()
        return self.repository.list_program_sections(program_id)

    def add_procedure_step(
        self, procedure_id: str, *, expected_updated_at: str, **fields: Any
    ) -> ProcedureStep:
        procedure = self.repository.get_procedure(procedure_id)
        self._require_fresh(procedure, expected_updated_at)
        self._require_draft(procedure, "Procedure")
        if "sequence" not in fields:
            existing = self.repository.list_procedure_steps(procedure_id)
            fields["sequence"] = max((item.sequence for item in existing), default=0) + 1
        self._require_sequence(fields, "Procedure step")
        self._require_text_fields(
            fields,
            {"title", "instructions"},
            {
                "responsible_role",
                "equipment",
                "preconditions",
                "expected_result",
                "acceptance_criteria",
                "evidence_required",
                "safety_controls",
                "contingency",
                "source_reference",
            },
            "Procedure step",
        )
        if "hold_point" in fields and not isinstance(fields["hold_point"], bool):
            raise ValidationError("hold_point must be a JSON boolean")
        for collection in ("parameters", "provenance"):
            if collection in fields and (
                not isinstance(fields[collection], list)
                or any(not isinstance(item, dict) for item in fields[collection])
            ):
                raise ValidationError(f"Procedure step {collection} must be an array of objects")
        if "parameters" in fields:
            self._require_parameters(fields["parameters"], "Procedure step parameters")
        step = self.repository.add_procedure_step(procedure_id, **fields)
        self._touch(procedure)
        self.session.flush()
        return step

    def update_procedure_step(
        self, procedure_id: str, step_id: str, *, expected_updated_at: str, changes: dict[str, Any]
    ) -> ProcedureStep:
        procedure = self.repository.get_procedure(procedure_id)
        self._require_fresh(procedure, expected_updated_at)
        self._require_draft(procedure, "Procedure")
        row = self.session.get(ProcedureStep, str(step_id))
        if row is None or row.procedure_id != procedure.id:
            raise ValidationError("Procedure step does not belong to this Procedure revision")
        allowed = {
            "title",
            "instructions",
            "responsible_role",
            "equipment",
            "preconditions",
            "parameters",
            "expected_result",
            "acceptance_criteria",
            "evidence_required",
            "hold_point",
            "safety_controls",
            "contingency",
            "source_reference",
            "completion_state",
            "provenance",
        }
        unknown = sorted(set(changes) - allowed)
        if unknown:
            raise ValidationError(
                "unknown Procedure step field(s)", fields=unknown, allowed=sorted(allowed)
            )
        if "completion_state" in changes:
            allowed_states = {
                "MISSING",
                "DRAFT",
                "SOURCE_PROVIDED",
                "EXTRACTED_UNVERIFIED",
                "NOT_APPLICABLE",
                "OWNER_DECISION_REQUIRED",
            }
            state = str(changes["completion_state"] or "").upper()
            if state not in allowed_states:
                raise ValidationError(
                    "step review/approval state cannot be self-assigned",
                    allowed=sorted(allowed_states),
                )
            changes["completion_state"] = state
        if (
            changes.get("completion_state") == "NOT_APPLICABLE"
            and not str(changes.get("instructions", row.instructions) or "").strip()
        ):
            raise ValidationError("NOT_APPLICABLE requires a recorded reason in step instructions")
        for key, value in changes.items():
            if key == "parameters":
                self._require_parameters(value, "Procedure step parameters")
            elif key == "provenance":
                if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
                    raise ValidationError("provenance must be an array of objects")
            elif key == "hold_point":
                if not isinstance(value, bool):
                    raise ValidationError("hold_point must be a JSON boolean")
            elif value is not None and not isinstance(value, str):
                raise ValidationError(f"Procedure step field {key!r} must be a string or null")
            if key in {"title", "instructions"} and (
                not isinstance(value, str) or not value.strip()
            ):
                raise ValidationError(f"Procedure step {key} must be a non-empty string")
            setattr(row, key, value)
        self._touch(procedure)
        self.session.flush()
        return row

    def reorder_procedure_steps(
        self, procedure_id: str, *, expected_updated_at: str, ordered_ids: list[str]
    ) -> list[ProcedureStep]:
        procedure = self.repository.get_procedure(procedure_id)
        self._require_fresh(procedure, expected_updated_at)
        self._require_draft(procedure, "Procedure")
        rows = self.repository.list_procedure_steps(procedure_id)
        if set(ordered_ids) != {row.id for row in rows} or len(ordered_ids) != len(rows):
            raise ValidationError("ordered_ids must list every step exactly once")
        offset = len(rows) + 100
        for row in rows:
            row.sequence += offset
        self.session.flush()
        by_id = {row.id: row for row in rows}
        for sequence, row_id in enumerate(ordered_ids, 1):
            by_id[row_id].sequence = sequence
        self._touch(procedure)
        self.session.flush()
        return self.repository.list_procedure_steps(procedure_id)

    def validate_program(self, program_id: str) -> dict[str, Any]:
        program = self.repository.get_program(program_id)
        sections = self.repository.list_program_sections(program_id)
        targets = self.repository.list_targets(program_id)
        missing: list[str] = []
        if not program.title.strip():
            missing.append("title")
        if not (program.well_id or program.field_id or program.project_id):
            missing.append("scope")
        if not program.author:
            missing.append("author")
        if not sections:
            missing.append("structured_sections")
        if not targets:
            missing.append("planned_targets")
        unresolved = [
            f"section:{section.section_key}"
            for section in sections
            if section.completion_state
            in {"MISSING", "EXTRACTED_UNVERIFIED", "OWNER_DECISION_REQUIRED"}
        ]
        return {
            "record_type": "drilling_program",
            "record_id": program.id,
            "revision": program.revision,
            "status": str(program.status),
            "missing": missing,
            "unresolved_sections": unresolved,
            "ready_for_review": not missing and not unresolved,
            "engineering_adequacy_assessed": False,
            "approval_is_not_implied": True,
        }

    def validate_procedure(self, procedure_id: str) -> dict[str, Any]:
        procedure = self.repository.get_procedure(procedure_id)
        steps = self.repository.list_procedure_steps(procedure_id)
        missing: list[str] = []
        if not procedure.title.strip():
            missing.append("title")
        if not procedure.description.strip():
            missing.append("purpose_and_scope")
        if not (procedure.well_id or procedure.field_id or procedure.project_id):
            missing.append("scope")
        if not steps:
            missing.append("structured_steps")
        incomplete_steps = []
        for step in steps:
            gaps = [
                name
                for name, value in (
                    ("instructions", step.instructions),
                    ("responsible_role", step.responsible_role),
                    ("acceptance_criteria", step.acceptance_criteria),
                )
                if not str(value or "").strip()
            ]
            if (
                str(step.instructions or "").startswith("AUTHOR INPUT REQUIRED")
                and "instructions" not in gaps
            ):
                gaps.append("instructions")
            if step.completion_state in {
                "MISSING",
                "EXTRACTED_UNVERIFIED",
                "OWNER_DECISION_REQUIRED",
            }:
                gaps.append("completion_state")
            required_inputs = []
            for parameter in step.parameters or []:
                if not isinstance(parameter, dict) or not str(parameter.get("name", "")).startswith(
                    "author_input_required:"
                ):
                    continue
                requirement = parameter.get("value")
                if not isinstance(requirement, dict):
                    continue
                field = str(requirement.get("field", ""))
                if field in gaps:
                    required_inputs.append(requirement)
            if gaps:
                incomplete_steps.append(
                    {
                        "sequence": step.sequence,
                        "missing": sorted(set(gaps)),
                        "author_inputs_required": required_inputs,
                    }
                )
        return {
            "record_type": "procedure",
            "record_id": procedure.id,
            "revision": procedure.revision,
            "status": str(procedure.status),
            "missing": missing,
            "incomplete_steps": incomplete_steps,
            "required_author_inputs": [
                {"sequence": item["sequence"], **requirement}
                for item in incomplete_steps
                for requirement in item["author_inputs_required"]
            ],
            "ready_for_review": not missing and not incomplete_steps,
            "engineering_adequacy_assessed": False,
            "approval_is_not_implied": True,
        }

    def submit(self, record_type: str, record_id: str, *, expected_updated_at: str, by: str) -> Any:
        kind = str(record_type).strip().lower()
        if kind == "program":
            row = self.repository.get_program(record_id)
            self._require_fresh(row, expected_updated_at)
            result = self.validate_program(record_id)
            if not result["ready_for_review"]:
                raise ValidationError(
                    "Program is incomplete for review submission", checklist=result
                )
            if not by or by != row.author:
                raise ValidationError("Program submission must be recorded by its declared author")
            self._touch(row)
            return self.repository.set_program_status(
                record_id,
                ProgramLifecycle.IN_REVIEW,
                by=by,
                reason="submitted for technical review",
            )
        if kind == "procedure":
            row = self.repository.get_procedure(record_id)
            self._require_fresh(row, expected_updated_at)
            result = self.validate_procedure(record_id)
            if not result["ready_for_review"]:
                raise ValidationError(
                    "Procedure is incomplete for review submission", checklist=result
                )
            if not by or by != row.created_by:
                raise ValidationError(
                    "Procedure submission must be recorded by its declared author"
                )
            self._touch(row)
            return self.repository.set_procedure_status(
                record_id,
                ProcedureLifecycle.IN_REVIEW,
                by=by,
                reason="submitted for technical review",
            )
        raise ValidationError("record_type must be 'program' or 'procedure'")

    def record_review(
        self, record_type: str, record_id: str, *, expected_updated_at: str, by: str, note: str
    ) -> Any:
        if not str(by or "").strip() or not str(note or "").strip():
            raise ValidationError(
                "a technical review requires a reviewer attribution and a reasoned note"
            )
        kind = str(record_type).strip().lower()
        if kind == "program":
            row = self.repository.get_program(record_id)
            self._require_fresh(row, expected_updated_at)
            if str(row.status) != str(ProgramLifecycle.IN_REVIEW):
                raise ValidationError("a Program can be reviewed only while IN_REVIEW")
            if row.author and by == row.author:
                raise ValidationError("the declared Program author cannot also be its reviewer")
            row.reviewer = by
            self._append_status_note(row, "Technical review", note)
        elif kind == "procedure":
            row = self.repository.get_procedure(record_id)
            self._require_fresh(row, expected_updated_at)
            if str(row.status) != str(ProcedureLifecycle.IN_REVIEW):
                raise ValidationError("a Procedure can be reviewed only while IN_REVIEW")
            if by == row.created_by:
                raise ValidationError("the declared Procedure author cannot also be its reviewer")
            row.reviewer = by
            row.reviewed_at = datetime.now(UTC)
            self._append_status_note(row, "Technical review", note)
        else:
            raise ValidationError("record_type must be 'program' or 'procedure'")
        self._touch(row)
        AuditLog(self.session).record(
            action="engineering.technical_review.recorded",
            subject_type=kind,
            subject_id=str(row.id),
            actor=by,
            detail={
                "revision": int(row.revision),
                "note": note,
                "status_at_review": str(row.status),
                "actor_string_is_authenticated": False,
            },
        )
        self.session.flush()
        return row

    def decide(
        self,
        record_type: str,
        record_id: str,
        *,
        expected_updated_at: str,
        by: str,
        approved: bool,
        reason: str,
    ) -> Any:
        kind = str(record_type).strip().lower()
        if kind == "program":
            row = self.repository.get_program(record_id)
            self._require_fresh(row, expected_updated_at)
            if str(row.status) != str(ProgramLifecycle.IN_REVIEW) or not row.reviewer:
                raise ValidationError(
                    "a Program requires recorded technical review before a decision"
                )
            if by != row.reviewer or by == row.author:
                raise ValidationError(
                    "decision must match the recorded non-author reviewer attribution"
                )
            if not reason.strip():
                raise ValidationError("a review decision requires a reason")
            if approved:
                validation = self.validate_program(record_id)
                if not validation["ready_for_review"]:
                    raise ValidationError(
                        "Program no longer meets its review checklist", checklist=validation
                    )
                self._touch(row)
                return self.repository.approve_program(record_id, by=by, note=reason)
            self._append_status_note(row, "Review decision (returned to draft)", reason)
            self._touch(row)
            changed = self.repository.set_program_status(
                record_id, ProgramLifecycle.DRAFT, by=by, reason=reason
            )
            changed.reviewer = None
            self.session.flush()
            return changed
        if kind == "procedure":
            row = self.repository.get_procedure(record_id)
            self._require_fresh(row, expected_updated_at)
            if str(row.status) != str(ProcedureLifecycle.IN_REVIEW) or not row.reviewer:
                raise ValidationError(
                    "a Procedure requires recorded technical review before a decision"
                )
            if by != row.reviewer or by == row.created_by:
                raise ValidationError(
                    "decision must match the recorded non-author reviewer attribution"
                )
            if not reason.strip():
                raise ValidationError("a review decision requires a reason")
            if approved:
                validation = self.validate_procedure(record_id)
                if not validation["ready_for_review"]:
                    raise ValidationError(
                        "Procedure no longer meets its review checklist", checklist=validation
                    )
                self._touch(row)
                return self.repository.approve_procedure(record_id, by=by, note=reason)
            self._append_status_note(row, "Review decision (returned to draft)", reason)
            self._touch(row)
            changed = self.repository.set_procedure_status(
                record_id, ProcedureLifecycle.DRAFT, by=by, reason=reason
            )
            changed.reviewer = None
            changed.reviewed_at = None
            self.session.flush()
            return changed
        raise ValidationError("record_type must be 'program' or 'procedure'")

    def compare_programs(self, left_id: str, right_id: str) -> dict[str, Any]:
        left, right = self.repository.get_program(left_id), self.repository.get_program(right_id)
        if not left.code or left.code != right.code or left.well_id != right.well_id:
            raise ValidationError(
                "only revisions sharing a non-empty Program code and well may be compared"
            )
        left_sections = {r.sequence: r for r in self.repository.list_program_sections(left_id)}
        right_sections = {r.sequence: r for r in self.repository.list_program_sections(right_id)}
        left_targets = {r.sequence: r for r in self.repository.list_targets(left_id)}
        right_targets = {r.sequence: r for r in self.repository.list_targets(right_id)}
        section_changes = []
        for sequence in sorted(set(left_sections) | set(right_sections)):
            a, b = left_sections.get(sequence), right_sections.get(sequence)
            if (
                a is None
                or b is None
                or (a.title, a.content, a.completion_state)
                != (b.title, b.content, b.completion_state)
            ):
                section_changes.append(
                    {
                        "sequence": sequence,
                        "before": _section_payload(a),
                        "after": _section_payload(b),
                    }
                )
        target_changes = []
        for sequence in sorted(set(left_targets) | set(right_targets)):
            a, b = left_targets.get(sequence), right_targets.get(sequence)
            if a is None or b is None or _target_values(a) != _target_values(b):
                target_changes.append(
                    {"sequence": sequence, "before": _target_values(a), "after": _target_values(b)}
                )
        return {
            "record_type": "drilling_program_revision_comparison",
            "left": {"id": left.id, "revision": left.revision, "status": str(left.status)},
            "right": {"id": right.id, "revision": right.revision, "status": str(right.status)},
            "section_changes": section_changes,
            "target_changes": target_changes,
            "engineering_significance_assessed": False,
        }

    def compare_procedures(self, left_id: str, right_id: str) -> dict[str, Any]:
        left, right = (
            self.repository.get_procedure(left_id),
            self.repository.get_procedure(right_id),
        )
        if not left.code or left.code != right.code:
            raise ValidationError(
                "only revisions sharing a non-empty Procedure code may be compared"
            )
        a_steps = {r.sequence: r for r in self.repository.list_procedure_steps(left_id)}
        b_steps = {r.sequence: r for r in self.repository.list_procedure_steps(right_id)}
        changes = []
        for sequence in sorted(set(a_steps) | set(b_steps)):
            a, b = a_steps.get(sequence), b_steps.get(sequence)
            if a is None or b is None or _step_payload(a) != _step_payload(b):
                changes.append(
                    {"sequence": sequence, "before": _step_payload(a), "after": _step_payload(b)}
                )
        return {
            "record_type": "procedure_revision_comparison",
            "left": {"id": left.id, "revision": left.revision, "status": str(left.status)},
            "right": {"id": right.id, "revision": right.revision, "status": str(right.status)},
            "step_changes": changes,
            "engineering_significance_assessed": False,
        }

    def generate_procedure_from_program(
        self,
        program_id: str,
        *,
        title: str,
        code: str = "",
        created_by: str,
        note: str = "",
    ) -> Any:
        """Create an actionable, explicitly incomplete Procedure draft from one Program revision.

        Only canonical sections classified as operational generate procedure-family steps.
        Section prose, explicitly associated target values, source IDs and provenance remain in
        the complete source mapping. They are not copied to each generated step unless a reviewed
        step-applicability mapping exists. Non-operational sections are never turned into
        fictitious instructions; generated steps remain technically incomplete and unapproved.
        """
        from .templates import (
            PROCEDURE_FAMILIES,
            PROGRAM_SECTION_PROCEDURE_DISPOSITION,
        )

        if not str(title or "").strip():
            raise ValidationError("generate-from-program requires a non-empty title")
        if not str(created_by or "").strip():
            raise ValidationError("generate-from-program requires a declared actor attribution")
        program = self.repository.get_program(program_id)
        sections = self.repository.list_program_sections(program_id)
        targets = self.repository.list_targets(program_id)
        well_id = program.well_id or None
        mapping: list[dict[str, Any]] = []
        family_sections: list[tuple[Any, str, dict[str, Any], list[Any]]] = []
        section_targets_by_id: dict[str, list[Any]] = {section.id: [] for section in sections}
        unmapped_targets: list[dict[str, Any]] = []
        for target in targets:
            associated_section, association_issue = _target_section_association(target, sections)
            if associated_section is None:
                unmapped_targets.append(
                    {
                        "program_target_id": target.id,
                        "name": target.name,
                        "reason": association_issue,
                    }
                )
            else:
                section_targets_by_id[associated_section.id].append(target)
        for section in sections:
            disposition = PROGRAM_SECTION_PROCEDURE_DISPOSITION.get(section.section_key)
            if disposition is None:
                disposition = {
                    "disposition": "AUTHOR_INPUT_REQUIRED",
                    "reason": "Custom section has no canonical downstream mapping; author must classify it.",
                }
            section_targets = section_targets_by_id[section.id]
            family_key = disposition.get("family")
            target_context = [
                {
                    "program_target_id": target.id,
                    "name": target.name,
                    "values": [
                        {
                            "field": field,
                            "value": value,
                            "unit": unit,
                            "source_references": _target_source_references(target),
                        }
                        for field, value, unit in _procedure_target_values(target, family_key)
                    ],
                    "source_references": _target_source_references(target),
                    "target_provenance": [
                        dict(item) for item in target.provenance or [] if isinstance(item, dict)
                    ],
                    "applicability": "SECTION_OR_FAMILY_CONTEXT_NOT_ASSIGNED_TO_STEPS",
                }
                for target in section_targets
            ]
            entry = {
                "program_section_id": section.id,
                "sequence": section.sequence,
                "section_key": section.section_key,
                "title": section.title,
                "disposition": disposition["disposition"],
                "reason": disposition["reason"],
                "completion_state": section.completion_state,
                "source_reference": section.source_reference,
                "content": section.content,
                "origin": section.origin,
                "provenance": section.provenance or [],
                "procedure_family": family_key,
                "procedure_family_version": (
                    PROCEDURE_FAMILIES[family_key]["version"]
                    if family_key in PROCEDURE_FAMILIES
                    else None
                ),
                "explicitly_associated_target_ids": [target.id for target in section_targets],
                "family_target_context": target_context,
                "is_present": True,
            }
            mapping.append(entry)
            if family_key in PROCEDURE_FAMILIES:
                family_sections.append((section, family_key, disposition, section_targets))

        # A sparse or hand-authored Program still needs a reviewable disposition for every
        # canonical section. Missing entries are projections only: they are not persisted as
        # invented ProgramSection rows and never produce Procedure steps.
        from .templates import PROGRAM_TEMPLATES

        canonical_sections = PROGRAM_TEMPLATES["professional_drilling_program_17"]["sections"]
        present_keys = {section.section_key for section in sections}
        for canonical_sequence, (section_key, canonical_title) in enumerate(
            canonical_sections, start=1
        ):
            if section_key in present_keys:
                continue
            disposition = PROGRAM_SECTION_PROCEDURE_DISPOSITION[section_key]
            family_key = disposition.get("family")
            mapping.append(
                {
                    "program_section_id": None,
                    "sequence": canonical_sequence,
                    "section_key": section_key,
                    "title": canonical_title,
                    "disposition": disposition["disposition"],
                    "reason": disposition["reason"],
                    "completion_state": "MISSING",
                    "source_reference": None,
                    "content": "",
                    "origin": None,
                    "provenance": [],
                    "procedure_family": family_key,
                    "procedure_family_version": (
                        PROCEDURE_FAMILIES[family_key]["version"]
                        if family_key in PROCEDURE_FAMILIES
                        else None
                    ),
                    "explicitly_associated_target_ids": [],
                    "family_target_context": [],
                    "is_present": False,
                }
            )
        canonical_rank = {key: index for index, (key, _title) in enumerate(canonical_sections)}
        mapping.sort(
            key=lambda item: (
                canonical_rank.get(item["section_key"], len(canonical_rank)),
                item["sequence"],
            )
        )

        family_versions = {
            family_key: PROCEDURE_FAMILIES[family_key]["version"]
            for _section, family_key, _disposition, _targets in family_sections
        }
        procedure_type = (
            next(iter(family_versions))
            if len(family_versions) == 1
            else "multi_family"
            if family_versions
            else "program_derived"
        )
        procedure = self.repository.create_procedure(
            title=title.strip(),
            code=str(code or ""),
            procedure_type=procedure_type,
            created_by=created_by.strip(),
            origin="DERIVED",
            well_id=well_id,
            attributes={
                "source_program_revision_id": program.id,
                "procedure_family_versions": family_versions,
            },
            provenance=[
                {
                    "event": "generated_from_program",
                    "mapping_version": 1,
                    "program_revision_id": program.id,
                    "program_code": program.code,
                    "program_revision": program.revision,
                    "mapping": mapping,
                    "unmapped_program_targets": unmapped_targets,
                    "qualification": "DRAFT_ONLY_ENGINEERING_ADEQUACY_NOT_ASSESSED",
                }
            ],
        )
        token = self._token(procedure)
        sequence = 0
        for section, family_key, _disposition, _section_targets in family_sections:
            family = PROCEDURE_FAMILIES[family_key]
            # Program prose and numeric targets stay in the section/family source map.
            # They are not copied into every generated step: absent explicit step
            # applicability, such a copy falsely suggests each value governs each step.
            for step_spec in family["steps"]:
                sequence += 1
                step_title = f"[{family_key} v{family['version']}] {step_spec['title']}"
                missing_fields = [
                    {
                        "field": "instructions",
                        "why": "A controlled, step-specific instruction is not present in the linked Program section.",
                        "expected_input": "approved instruction text",
                        "authority": "controlled procedure/reference and human technical review",
                    },
                    {
                        "field": "responsible_role",
                        "why": "The Program does not explicitly assign the responsible role for this step.",
                        "expected_input": "role name or role-matrix reference",
                        "authority": "operator-approved roles and responsibilities",
                    },
                    {
                        "field": "acceptance_criteria",
                        "why": "No verified acceptance limit or evidence criterion is inferred by the generator.",
                        "expected_input": "criterion text with units where applicable",
                        "authority": "controlled engineering basis and human technical review",
                    },
                    {
                        "field": "completion_state",
                        "why": "Generated content remains OWNER_DECISION_REQUIRED until the author supplies and verifies the required content.",
                        "expected_input": "SOURCE_PROVIDED after source-backed author completion",
                        "authority": "author declaration followed by the normal separate review workflow",
                    },
                ]
                required_parameters = [
                    {
                        "name": f"author_input_required:{item['field']}",
                        "value": item,
                        "unit": "text",
                        "source_reference": section.source_reference,
                        "provenance": [
                            {
                                "program_revision_id": program.id,
                                "program_section_id": section.id,
                                "procedure_family": family_key,
                                "procedure_family_version": family["version"],
                            }
                        ],
                    }
                    for item in missing_fields
                ]
                self.add_procedure_step(
                    procedure.id,
                    expected_updated_at=token,
                    sequence=sequence,
                    title=step_title,
                    instructions=(
                        f"AUTHOR INPUT REQUIRED for {step_title}: provide a controlled, "
                        "step-specific instruction. This draft does not contain an approved "
                        "operating instruction."
                    ),
                    parameters=required_parameters,
                    hold_point=bool(step_spec.get("hold_point", False)),
                    completion_state="OWNER_DECISION_REQUIRED",
                    source_reference=section.source_reference,
                    provenance=[
                        {
                            "event": "generated_from_program_section",
                            "mapping_version": 1,
                            "program_revision_id": program.id,
                            "program_section_id": section.id,
                            "program_section_key": section.section_key,
                            "program_section_state": section.completion_state,
                            "procedure_family": family_key,
                            "procedure_family_version": family["version"],
                            "target_ids": [target.id for target in _section_targets],
                            "target_applicability": "SECTION_OR_FAMILY_CONTEXT_NOT_ASSIGNED_TO_STEPS",
                            "kind": "required_author_inputs_only",
                        }
                    ],
                )
                token = self._token(procedure)
        linked = self.link_procedure_to_program(
            procedure.id,
            program.id,
            expected_updated_at=token,
            by=created_by,
            note=note or "generated from this exact Program revision; source mapping retained",
        )
        return linked

    def record_step_execution(
        self,
        procedure_id: str,
        step_id: str,
        *,
        performed_by: str,
        outcome: str,
        note: str = "",
        evidence: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Append an immutable execution event for an exact approved Procedure revision.

        Events use the existing append-only AuditEvent store, not mutable step provenance.
        Declared actor text is attribution only; this application does not authenticate users.
        """
        allowed = {"EXECUTED", "NOT_EXECUTED", "DEVIATED"}
        outcome = str(outcome or "").strip().upper()
        if outcome not in allowed:
            raise ValidationError(
                "execution outcome must be one of EXECUTED, NOT_EXECUTED, DEVIATED",
                allowed=sorted(allowed),
                got=outcome,
            )
        actor = str(performed_by or "").strip()
        if not actor:
            raise ValidationError("an execution record requires a declared performer attribution")
        if len(actor) > 80:
            raise ValidationError("execution actor attribution must be at most 80 characters")
        note_text = str(note or "").strip()
        if outcome == "DEVIATED" and not note_text:
            raise ValidationError("a DEVIATED execution outcome requires a reason in the note")
        evidence_items = _validate_execution_evidence(evidence, self.session)

        procedure = self.repository.get_procedure(procedure_id)
        if not procedure.is_current or str(procedure.status) != "APPROVED":
            raise ValidationError(
                "execution records require the current APPROVED Procedure revision",
                procedure_revision_id=procedure.id,
                status=str(procedure.status),
                is_current=bool(procedure.is_current),
            )
        link = self.procedure_program_link(procedure.id)
        if link.get("link_status") == "NONE" or not link.get("program_revision_id"):
            raise ValidationError(
                "execution records require an exact linked current Program revision",
                procedure_revision_id=procedure.id,
            )
        if link.get("link_status") != "LINKED":
            raise ValidationError(
                "execution is blocked until the exact linked Program revision is current; review and disposition the dependency first",
                program_revision_id=link.get("program_revision_id"),
                link_status=link.get("link_status"),
            )
        step = next(
            (
                item
                for item in self.repository.list_procedure_steps(procedure.id)
                if item.id == step_id
            ),
            None,
        )
        if step is None:
            raise ValidationError("step does not belong to this Procedure revision")
        audit_row = AuditLog(self.session).record(
            action="engineering.procedure_step_execution_recorded",
            subject_type="procedure_step",
            subject_id=step.id,
            actor=actor,
            detail={
                "event": "execution_record",
                "event_schema_version": 1,
                "procedure_revision_id": procedure.id,
                "procedure_code": procedure.code,
                "procedure_revision": procedure.revision,
                "procedure_status": str(procedure.status),
                "program_revision_id": link["program_revision_id"],
                "program_revision_status": link.get("program_status"),
                "step_id": step.id,
                "step_sequence": step.sequence,
                "outcome": outcome,
                "performed_by": actor,
                "actor_identity_status": "DECLARED_ATTRIBUTION_NOT_AUTHENTICATED",
                "authenticated_actor_id": None,
                "note": note_text,
                "deviation_details": note_text if outcome == "DEVIATED" else None,
                "evidence": evidence_items,
                "step_content_modified": False,
            },
        )
        self.session.flush()
        return {
            **(audit_row.detail or {}),
            "audit_event_id": audit_row.id,
            "recorded_at": self._audit_timestamp(audit_row.at),
        }

    def list_step_executions(self, procedure_id: str, step_id: str) -> list[dict[str, Any]]:
        """Read immutable execution events for one exact Procedure revision and step."""
        procedure = self.repository.get_procedure(procedure_id)
        step = next(
            (
                item
                for item in self.repository.list_procedure_steps(procedure.id)
                if item.id == step_id
            ),
            None,
        )
        if step is None:
            raise ValidationError("step does not belong to this Procedure revision")
        rows = self.session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.subject_type == "procedure_step",
                AuditEvent.subject_id == step.id,
                AuditEvent.action == "engineering.procedure_step_execution_recorded",
            )
            .order_by(AuditEvent.at, AuditEvent.id)
        )
        events = [
            {
                **(row.detail or {}),
                "audit_event_id": row.id,
                "recorded_at": self._audit_timestamp(row.at),
                "immutability_status": "APPEND_ONLY_AUDIT_EVENT",
            }
            for row in rows
            if (row.detail or {}).get("event") == "execution_record"
            and (row.detail or {}).get("procedure_revision_id") == procedure.id
            and (row.detail or {}).get("step_id") == step.id
        ]
        # Earlier builds placed execution dictionaries in mutable step provenance. Preserve
        # visibility of those rows without misrepresenting them as immutable audit events.
        for index, legacy in enumerate(step.provenance or []):
            if (
                isinstance(legacy, dict)
                and legacy.get("event") == "execution_record"
                and legacy.get("step_id") == step.id
            ):
                events.append(
                    {
                        **legacy,
                        "audit_event_id": f"legacy:{procedure.id}:{step.id}:{index}",
                        "event_schema_version": 0,
                        "immutability_status": "LEGACY_MUTABLE_STEP_PROVENANCE",
                    }
                )
        return sorted(
            events,
            key=lambda event: (str(event.get("recorded_at") or ""), str(event["audit_event_id"])),
        )

    def link_procedure_to_program(
        self,
        procedure_id: str,
        program_id: str,
        *,
        expected_updated_at: str,
        by: str,
        note: str = "",
    ) -> Any:
        """Point a current DRAFT procedure at one exact Program revision.

        The link is never inferred from names or titles: it names a concrete
        ``drilling_program`` row, which is one exact revision.  Cross-well links are
        refused, and relinking is an explicit authoring action on the current DRAFT only.
        """
        procedure = self.repository.get_procedure(procedure_id)
        self._require_fresh(procedure, expected_updated_at)
        self._require_draft(procedure, "Procedure")
        program = self.repository.get_program(program_id)
        if procedure.well_id and program.well_id and procedure.well_id != program.well_id:
            raise ValidationError(
                "a Procedure can only link to a Program of the same well; cross-well links are refused"
            )
        actor = str(by or "").strip()
        if not actor:
            raise ValidationError("a Program link requires a declared actor attribution")
        if len(actor) > 80:
            raise ValidationError("Program link actor attribution must be at most 80 characters")
        previous_program_id = procedure.program_revision_id
        procedure.program_revision_id = program.id
        procedure.program_link_status = "LINKED"
        self._append_status_note(
            procedure,
            "Program link",
            f"linked to Program {program.code or program.id} revision {program.revision}"
            + (f" ({note.strip()})" if note.strip() else ""),
        )
        self._touch(procedure)
        self.session.flush()
        AuditLog(self.session).record(
            action="engineering.procedure_program_link_changed",
            subject_type="procedure_record",
            subject_id=procedure.id,
            actor=actor,
            detail={
                "procedure_id": procedure.id,
                "previous_program_revision_id": previous_program_id,
                "program_revision_id": program.id,
                "program_code": program.code,
                "program_revision": program.revision,
                "note": note.strip(),
            },
        )
        self.session.flush()
        return procedure

    def procedure_program_link(self, procedure_id: str) -> dict[str, Any]:
        """Return the exact-revision link with its live staleness status."""
        procedure = self.repository.get_procedure(procedure_id)
        linked_id = procedure.program_revision_id
        if not linked_id:
            return {
                "procedure_id": procedure.id,
                "program_revision_id": None,
                "link_status": "NONE",
                "review_needed": False,
            }
        program = self.repository.get_program(linked_id)
        if program.code:
            current_same_code = self.session.scalar(
                select(DrillingProgram).where(
                    DrillingProgram.code == program.code,
                    DrillingProgram.is_current.is_(True),
                )
            )
            stale = not program.is_current or (
                current_same_code is not None and current_same_code.id != program.id
            )
        else:
            stale = not program.is_current
        # This is a projection only. In particular, a show/list operation must never
        # write back a cached link status or advance the Procedure concurrency token.
        return {
            "procedure_id": procedure.id,
            "program_revision_id": program.id,
            "program_code": program.code,
            "program_revision": program.revision,
            "program_status": str(program.status),
            "link_status": "STALE" if stale else "LINKED",
            "review_needed": stale,
            "automatic_relink_performed": False,
        }

    def program_linked_procedures(self, program_id: str) -> dict[str, Any]:
        """List procedures linked to this exact Program revision and any stale ones."""
        program = self.repository.get_program(program_id)
        if program.code:
            chain_program_ids = set(
                self.session.scalars(
                    select(DrillingProgram.id).where(DrillingProgram.code == program.code)
                )
            )
        else:
            # Uncoded Programs have no logical identity key. Restrict the projection to the
            # explicit supersession chain connected to the requested revision.
            candidates = list(
                self.session.scalars(select(DrillingProgram).where(DrillingProgram.code.is_(None)))
            )
            chain_program_ids = {program.id}
            changed = True
            while changed:
                changed = False
                for candidate in candidates:
                    if candidate.id in chain_program_ids:
                        continue
                    if candidate.supersedes_id in chain_program_ids:
                        chain_program_ids.add(candidate.id)
                        changed = True
        rows = list(
            self.session.scalars(
                select(ProcedureRecord).where(
                    ProcedureRecord.program_revision_id.in_(chain_program_ids)
                )
            )
        )
        linked, stale = [], []
        for row in rows:
            info = self.procedure_program_link(row.id)
            entry = {
                "procedure_id": row.id,
                "code": row.code,
                "revision": row.revision,
                "status": str(row.status),
                "link_status": info["link_status"],
            }
            if info["program_revision_id"] == program.id and info["link_status"] == "LINKED":
                linked.append(entry)
            elif info["link_status"] == "STALE":
                stale.append(entry)
        return {
            "program_id": program.id,
            "program_code": program.code,
            "program_revision": program.revision,
            "linked_procedures": linked,
            "stale_links": stale,
            "automatic_relink_performed": False,
        }


def _section_payload(row: ProgramSection | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row.id,
        "section_key": row.section_key,
        "title": row.title,
        "content": row.content,
        "completion_state": row.completion_state,
        "source_reference": row.source_reference,
        "provenance": row.provenance or [],
    }


def _target_values(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    names = (
        "name",
        "hole_size_in",
        "casing_program",
        "formation_top",
        "planned_depth_md_value",
        "planned_depth_md_unit",
        "planned_duration_days",
        "planned_mud_weight_value",
        "planned_mud_weight_unit",
        "planned_npt_hours",
        "planned_cost_value",
        "planned_cost_unit",
    )
    return {name: getattr(row, name) for name in names}


def _step_payload(row: ProcedureStep | None) -> dict[str, Any] | None:
    if row is None:
        return None
    names = (
        "title",
        "instructions",
        "responsible_role",
        "equipment",
        "preconditions",
        "parameters",
        "expected_result",
        "acceptance_criteria",
        "evidence_required",
        "hold_point",
        "safety_controls",
        "contingency",
        "source_reference",
        "provenance",
    )
    return {name: getattr(row, name) for name in names}
