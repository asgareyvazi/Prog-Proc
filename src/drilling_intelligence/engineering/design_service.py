"""Revision-aware Mud Program and engineering calculation service boundaries.

Declared names are attribution only, never authentication. SourceVersion links are
exact identity links; their presence says the source is registered, not that a value
was verified or approved. Each design/case revision is append-only by API convention.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.enums import CalculationStatus, KnowledgeOrigin, RecordState
from ..core.errors import ValidationError
from ..core.ids import new_id
from ..database.models import (
    BhaComponent,
    BhaReport,
    BitRecord,
    Calculation,
    Document,
    DocumentVersion,
    DrillingProgram,
    HydraulicCase,
    HydraulicCaseSegment,
    MudProgramProperty,
    MudProgramRevision,
    MudRheologyReading,
    MudRheologyTest,
    ProgramSection,
    Well,
    WellSection,
)
from .hydraulics import HydraulicFluid, HydraulicsResult, calculate_hydraulics
from .repository import EngineeringRepository
from .rheology_models import RheologyFit, fit_rheology

_MUD_UNITS: dict[str, set[str]] = {
    "mud_density": {"ppg", "kg/m3"},
    "plastic_viscosity": {"cP", "Pa.s"},
    "dynamic_viscosity": {"cP", "mPa.s", "Pa.s"},
    "yield_point": {"lb/100ft2", "Pa"},
    "gel_10s": {"lb/100ft2", "Pa"},
    "gel_10m": {"lb/100ft2", "Pa"},
    "gel_30m": {"lb/100ft2", "Pa"},
    "funnel_viscosity": {"s/qt", "s/L"},
    "ph": {"pH"},
    "fluid_loss": {"mL/30min"},
    "chloride": {"mg/L"},
    "solids": {"vol%"},
    "low_gravity_solids": {"vol%"},
    "sand_content": {"vol%"},
    "electrical_stability": {"V"},
}
_LENGTH_TO_M = {"m": 1.0, "ft": 0.3048, "in": 0.0254, "mm": 0.001}
_FLOW_TO_M3_S = {"m3/s": 1.0, "L/s": 0.001, "gpm": 0.0000630901964}
_PRESSURE_TO_PA = {"Pa": 1.0, "kPa": 1000.0, "MPa": 1_000_000.0, "psi": 6894.757293168}


def _finite(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValidationError(f"{label} must be finite numeric data") from exc
    if not math.isfinite(result):
        raise ValidationError(f"{label} must be finite numeric data")
    return result


def _json_mapping(value: Any, label: str, *, optional: bool = True) -> dict[str, Any] | None:
    if value is None and optional:
        return None
    if not isinstance(value, Mapping) or not value:
        raise ValidationError(f"{label} must be a non-empty JSON object")
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{label} must contain JSON-compatible finite values") from exc


def _unit_convert(value: Any, unit: str, factors: Mapping[str, float], label: str) -> float:
    token = str(unit or "").strip()
    if token not in factors:
        raise ValidationError(f"unsupported {label} unit", unit=token, supported=sorted(factors))
    number = _finite(value, label)
    return number * factors[token]


class EngineeringDesignService:
    """Transactional service for source-aware Mud Program and Mud rheology records."""

    def __init__(self, *, database: Any) -> None:
        if database is None:
            raise ValueError("design service requires an opened workspace database")
        self.database = database

    @classmethod
    def for_workspace(cls, workspace: Any) -> EngineeringDesignService:
        return cls(database=workspace.database)

    @contextmanager
    def _session(self, session: Session | None) -> Iterator[Session]:
        if session is not None:
            yield session
            return
        with self.database.unit_of_work() as owned:
            yield owned

    @staticmethod
    def _actor(value: str, label: str = "declared actor") -> str:
        actor = str(value or "").strip()
        if not actor:
            raise ValidationError(
                f"{label} attribution is required; identity is not authenticated by this field"
            )
        if len(actor) > 200:
            raise ValidationError(f"{label} attribution must be at most 200 characters")
        return actor

    @staticmethod
    def _source_snapshot(
        session: Session,
        *,
        document_id: str = "",
        document_version_id: str = "",
        source_reference: str = "",
        locator: Mapping[str, Any] | None = None,
        excerpt: str = "",
        require_source: bool = True,
    ) -> dict[str, Any]:
        doc_id = str(document_id or "").strip()
        version_id = str(document_version_id or "").strip()
        reference = str(source_reference or "").strip()
        locator_payload = _json_mapping(locator, "source locator") if locator is not None else None
        excerpt_text = str(excerpt or "").strip()
        if len(excerpt_text) > 4000:
            raise ValidationError("source excerpt must be at most 4000 characters")
        if version_id:
            version = session.get(DocumentVersion, version_id)
            if version is None:
                raise ValidationError(
                    "source citation references an unknown DocumentVersion",
                    document_version_id=version_id,
                )
            if doc_id and version.document_id != doc_id:
                raise ValidationError("source DocumentVersion belongs to a different Document")
            document = session.get(Document, version.document_id)
            if document is None:
                raise ValidationError("source DocumentVersion has no registered Document")
            return {
                "document_id": document.id,
                "document_version_id": version.id,
                "source_sha256": version.sha256,
                "source_reference": reference
                or f"{document.filename} — registered version {version.version_number}",
                "source_locator": locator_payload,
                "source_excerpt": excerpt_text or None,
                "source_state": "REGISTERED_VERSION_UNVERIFIED",
                "source_version_current": bool(version.is_current),
            }
        if doc_id:
            raise ValidationError("registered source selection requires an exact DocumentVersion")
        if require_source and not reference:
            raise ValidationError(
                "a source reference or exact registered DocumentVersion is required"
            )
        return {
            "document_id": None,
            "document_version_id": None,
            "source_sha256": None,
            "source_reference": reference,
            "source_locator": locator_payload,
            "source_excerpt": excerpt_text or None,
            "source_state": "UNVERIFIED_DECLARATION" if reference else "NO_SOURCE",
            "source_version_current": None,
        }

    @staticmethod
    def _check_scope(session: Session, well_id: str, section_id: str) -> None:
        well = session.get(Well, well_id)
        section = session.get(WellSection, section_id)
        if well is None:
            raise ValidationError("unknown well", well_id=well_id)
        if section is None or section.well_id != well_id:
            raise ValidationError(
                "hole section does not belong to selected well", section_id=section_id
            )

    @staticmethod
    def _normalize_md(value: Any, unit: str, label: str) -> float | None:
        if value in (None, ""):
            return None
        depth = _unit_convert(value, unit, {"m": 1.0, "ft": 0.3048}, label)
        if depth < 0:
            raise ValidationError(f"{label} must be non-negative")
        return depth

    @staticmethod
    def _property_payload(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        if not items:
            raise ValidationError(
                "Mud Program requires at least one explicitly stated target or range"
            )
        result: list[dict[str, Any]] = []
        seen: set[str] = set()
        for index, raw in enumerate(items, 1):
            if not isinstance(raw, Mapping):
                raise ValidationError(
                    "each Mud Program target must be a property mapping", row=index
                )
            key = str(raw.get("property_key") or "").strip().lower()
            unit = str(raw.get("unit") or "").strip()
            if not key or len(key) > 64:
                raise ValidationError(
                    "each Mud Program property needs a property key of at most 64 characters",
                    row=index,
                )
            if key in seen:
                raise ValidationError("duplicate Mud Program property key", property_key=key)
            seen.add(key)
            if not unit:
                raise ValidationError(
                    "each Mud Program property needs an explicit unit", property_key=key
                )
            allowed_units = _MUD_UNITS.get(key)
            if allowed_units is not None and unit not in allowed_units:
                raise ValidationError(
                    "unit is not supported for Mud Program property",
                    property_key=key,
                    unit=unit,
                    supported=sorted(allowed_units),
                )
            values: dict[str, float | None] = {}
            for field in ("minimum_value", "target_value", "maximum_value"):
                value = raw.get(field)
                values[field] = None if value in (None, "") else _finite(value, f"{key} {field}")
            low, target, high = (
                values["minimum_value"],
                values["target_value"],
                values["maximum_value"],
            )
            if low is None and target is None and high is None:
                raise ValidationError(
                    "a property target must state a minimum, target, or maximum", property_key=key
                )
            if low is not None and target is not None and low > target:
                raise ValidationError("property minimum exceeds target", property_key=key)
            if target is not None and high is not None and target > high:
                raise ValidationError("property target exceeds maximum", property_key=key)
            if low is not None and high is not None and low > high:
                raise ValidationError("property minimum exceeds maximum", property_key=key)
            result.append({**dict(raw), "property_key": key, "unit": unit, **values})
        return result

    def _validate_program_link(
        self, session: Session, drilling_program_id: str, program_section_id: str, well_id: str
    ) -> None:
        if bool(drilling_program_id) != bool(program_section_id):
            raise ValidationError(
                "exact Drilling Program revision and section must be selected together"
            )
        if not drilling_program_id:
            return
        program = session.get(DrillingProgram, drilling_program_id)
        section = session.get(ProgramSection, program_section_id)
        if program is None or program.well_id != well_id:
            raise ValidationError(
                "linked Drilling Program revision does not belong to selected well"
            )
        if section is None or section.program_id != program.id or section.section_key != "e_mud":
            raise ValidationError(
                "Mud Program must link to exact e_mud section of the selected Program revision"
            )

    def create_mud_program(
        self,
        *,
        well_id: str,
        section_id: str,
        title: str,
        mud_system: str,
        design_basis: str,
        properties: Sequence[Mapping[str, Any]],
        created_by: str,
        planned_md_top: Any = None,
        planned_md_bottom: Any = None,
        depth_unit: str = "m",
        planned_start_text: str = "",
        planned_end_text: str = "",
        source_reference: str = "",
        document_id: str = "",
        document_version_id: str = "",
        source_locator: Mapping[str, Any] | None = None,
        source_excerpt: str = "",
        drilling_program_id: str = "",
        drilling_program_section_id: str = "",
        assumptions: Sequence[str] = (),
        session: Session | None = None,
    ) -> MudProgramRevision:
        actor = self._actor(created_by, "Mud Program author")
        system = str(mud_system or "").strip().upper()
        if system not in {"WATER_BASED", "NON_AQUEOUS", "OTHER", "UNSPECIFIED"}:
            raise ValidationError(
                "mud system must be an explicit supported category",
                allowed=["WATER_BASED", "NON_AQUEOUS", "OTHER", "UNSPECIFIED"],
            )
        title_value = str(title or "").strip()
        if not title_value:
            raise ValidationError("Mud Program title is required")
        basis = str(design_basis or "").strip()
        if not basis:
            raise ValidationError("Mud Program design basis must be explicitly recorded")
        property_values = self._property_payload(properties)
        with self._session(session) as active:
            self._check_scope(active, str(well_id), str(section_id))
            self._validate_program_link(
                active, drilling_program_id, drilling_program_section_id, well_id
            )
            source = self._source_snapshot(
                active,
                document_id=document_id,
                document_version_id=document_version_id,
                source_reference=source_reference,
                locator=source_locator,
                excerpt=source_excerpt,
            )
            top = self._normalize_md(planned_md_top, depth_unit, "planned MD top")
            bottom = self._normalize_md(planned_md_bottom, depth_unit, "planned MD bottom")
            if top is not None and bottom is not None and bottom <= top:
                raise ValidationError("planned Mud Program MD bottom must exceed the top")
            record = MudProgramRevision(
                id=new_id("mudprog"),
                series_id=new_id("mudprogseries"),
                revision=1,
                is_current=True,
                well_id=str(well_id),
                section_id=str(section_id),
                title=title_value,
                mud_system=system,
                planned_md_top_m=top,
                planned_md_bottom_m=bottom,
                planned_start_text=str(planned_start_text or "").strip() or None,
                planned_end_text=str(planned_end_text or "").strip() or None,
                design_basis=basis,
                source_reference=source["source_reference"],
                document_id=source["document_id"],
                document_version_id=source["document_version_id"],
                source_sha256=source["source_sha256"],
                source_locator=source["source_locator"],
                source_excerpt=source["source_excerpt"],
                source_state=source["source_state"],
                drilling_program_id=drilling_program_id or None,
                drilling_program_section_id=drilling_program_section_id or None,
                review_status="DRAFT",
                created_by=actor,
                assumptions=[str(value).strip() for value in assumptions if str(value).strip()],
                provenance=[
                    {
                        "kind": "mud_program_design_basis",
                        "source_reference": source["source_reference"],
                        "document_id": source["document_id"],
                        "document_version_id": source["document_version_id"],
                        "sha256": source["source_sha256"],
                        "locator": source["source_locator"],
                        "source_state": source["source_state"],
                    }
                ],
            )
            active.add(record)
            active.flush()
            self._insert_properties(active, record.id, property_values, source)
            return record

    def _insert_properties(
        self,
        session: Session,
        revision_id: str,
        properties: Sequence[Mapping[str, Any]],
        parent_source: Mapping[str, Any],
    ) -> None:
        for item in properties:
            has_specific_source = bool(
                item.get("document_version_id")
                or item.get("document_id")
                or item.get("source_reference")
            )
            source = self._source_snapshot(
                session,
                document_id=str(item.get("document_id") or "")
                if has_specific_source
                else str(parent_source.get("document_id") or ""),
                document_version_id=str(item.get("document_version_id") or "")
                if has_specific_source
                else str(parent_source.get("document_version_id") or ""),
                source_reference=str(item.get("source_reference") or "")
                if has_specific_source
                else str(parent_source.get("source_reference") or ""),
                locator=item.get("source_locator")
                if has_specific_source
                else parent_source.get("source_locator"),
                excerpt=str(item.get("source_excerpt") or "")
                if has_specific_source
                else str(parent_source.get("source_excerpt") or ""),
            )
            if not source["source_reference"]:
                raise ValidationError(
                    "each target needs a declared or registered source",
                    property_key=item["property_key"],
                )
            session.add(
                MudProgramProperty(
                    id=new_id("mudtarget"),
                    program_revision_id=revision_id,
                    property_key=str(item["property_key"]),
                    minimum_value=item["minimum_value"],
                    target_value=item["target_value"],
                    maximum_value=item["maximum_value"],
                    unit=str(item["unit"]),
                    source_reference=source["source_reference"],
                    document_id=source["document_id"],
                    document_version_id=source["document_version_id"],
                    source_sha256=source["source_sha256"],
                    source_locator=source["source_locator"],
                    source_excerpt=source["source_excerpt"],
                    source_state=source["source_state"],
                    review_status="UNREVIEWED",
                )
            )

    def revise_mud_program(
        self,
        program_revision_id: str,
        *,
        created_by: str,
        properties: Sequence[Mapping[str, Any]] | None = None,
        title: str | None = None,
        mud_system: str | None = None,
        design_basis: str | None = None,
        planned_md_top: Any = None,
        planned_md_bottom: Any = None,
        depth_unit: str = "m",
        source_reference: str = "",
        document_id: str = "",
        document_version_id: str = "",
        source_locator: Mapping[str, Any] | None = None,
        source_excerpt: str = "",
        assumptions: Sequence[str] | None = None,
        session: Session | None = None,
    ) -> MudProgramRevision:
        actor = self._actor(created_by, "Mud Program author")
        with self._session(session) as active:
            previous = active.get(MudProgramRevision, str(program_revision_id))
            if previous is None:
                raise ValidationError(
                    "unknown Mud Program revision", revision_id=program_revision_id
                )
            if not previous.is_current:
                raise ValidationError("only the current Mud Program revision can be revised")
            old_properties = list(
                active.execute(
                    select(MudProgramProperty)
                    .where(MudProgramProperty.program_revision_id == previous.id)
                    .order_by(MudProgramProperty.property_key)
                ).scalars()
            )
            if properties is None:
                property_values = [
                    {
                        "property_key": row.property_key,
                        "minimum_value": row.minimum_value,
                        "target_value": row.target_value,
                        "maximum_value": row.maximum_value,
                        "unit": row.unit,
                        "source_reference": row.source_reference,
                        "document_id": row.document_id,
                        "document_version_id": row.document_version_id,
                        "source_locator": row.source_locator,
                        "source_excerpt": row.source_excerpt,
                    }
                    for row in old_properties
                ]
            else:
                property_values = self._property_payload(properties)
            parent_source = self._source_snapshot(
                active,
                document_id=document_id or str(previous.document_id or ""),
                document_version_id=document_version_id or str(previous.document_version_id or ""),
                source_reference=source_reference or previous.source_reference,
                locator=source_locator if source_locator is not None else previous.source_locator,
                excerpt=source_excerpt or str(previous.source_excerpt or ""),
            )
            system = str(mud_system or previous.mud_system).upper()
            if system not in {"WATER_BASED", "NON_AQUEOUS", "OTHER", "UNSPECIFIED"}:
                raise ValidationError("unsupported Mud Program system category")
            top = (
                self._normalize_md(planned_md_top, depth_unit, "planned MD top")
                if planned_md_top not in (None, "")
                else previous.planned_md_top_m
            )
            bottom = (
                self._normalize_md(planned_md_bottom, depth_unit, "planned MD bottom")
                if planned_md_bottom not in (None, "")
                else previous.planned_md_bottom_m
            )
            if top is not None and bottom is not None and bottom <= top:
                raise ValidationError("planned Mud Program MD bottom must exceed the top")
            previous.is_current = False
            revision = MudProgramRevision(
                id=new_id("mudprog"),
                series_id=previous.series_id,
                revision=previous.revision + 1,
                is_current=True,
                supersedes_id=previous.id,
                well_id=previous.well_id,
                section_id=previous.section_id,
                title=str(title or previous.title).strip(),
                mud_system=system,
                planned_md_top_m=top,
                planned_md_bottom_m=bottom,
                planned_start_text=previous.planned_start_text,
                planned_end_text=previous.planned_end_text,
                design_basis=str(design_basis or previous.design_basis).strip(),
                source_reference=parent_source["source_reference"],
                document_id=parent_source["document_id"],
                document_version_id=parent_source["document_version_id"],
                source_sha256=parent_source["source_sha256"],
                source_locator=parent_source["source_locator"],
                source_excerpt=parent_source["source_excerpt"],
                source_state=parent_source["source_state"],
                drilling_program_id=previous.drilling_program_id,
                drilling_program_section_id=previous.drilling_program_section_id,
                review_status="DRAFT",
                created_by=actor,
                assumptions=list(assumptions)
                if assumptions is not None
                else list(previous.assumptions or []),
                provenance=[
                    {
                        "kind": "mud_program_revision",
                        "supersedes_id": previous.id,
                        "source_reference": parent_source["source_reference"],
                        "document_version_id": parent_source["document_version_id"],
                        "sha256": parent_source["source_sha256"],
                        "source_state": parent_source["source_state"],
                    }
                ],
            )
            active.add(revision)
            active.flush()
            self._insert_properties(active, revision.id, property_values, parent_source)
            return revision

    def review_mud_program(
        self,
        revision_id: str,
        *,
        decision: str,
        actor: str,
        note: str = "",
        session: Session | None = None,
    ) -> MudProgramRevision:
        reviewer = self._actor(actor, "Mud Program review attribution")
        target = str(decision or "").strip().upper()
        if target not in {"TECHNICALLY_REVIEWED", "APPROVED", "REVIEW_REQUIRED"}:
            raise ValidationError(
                "invalid Mud Program review transition",
                allowed=["TECHNICALLY_REVIEWED", "APPROVED", "REVIEW_REQUIRED"],
            )
        with self._session(session) as active:
            row = active.get(MudProgramRevision, str(revision_id))
            if row is None:
                raise ValidationError("unknown Mud Program revision")
            allowed = {
                "DRAFT": {"TECHNICALLY_REVIEWED", "REVIEW_REQUIRED"},
                "TECHNICALLY_REVIEWED": {"APPROVED", "REVIEW_REQUIRED"},
                "REVIEW_REQUIRED": {"TECHNICALLY_REVIEWED"},
                "APPROVED": set(),
            }
            if target not in allowed.get(row.review_status, set()):
                raise ValidationError(
                    "Mud Program review transition is not permitted",
                    current=row.review_status,
                    requested=target,
                )
            row.review_status = target
            if target == "TECHNICALLY_REVIEWED":
                row.reviewed_by = reviewer
            if target == "APPROVED":
                row.approved_by = reviewer
            row.review_note = str(note or "").strip() or None
            return row

    def list_mud_programs(
        self, *, well_id: str = "", section_id: str = "", session: Session | None = None
    ) -> list[MudProgramRevision]:
        with self._session(session) as active:
            statement = select(MudProgramRevision)
            if well_id:
                statement = statement.where(MudProgramRevision.well_id == well_id)
            if section_id:
                statement = statement.where(MudProgramRevision.section_id == section_id)
            return list(
                active.execute(
                    statement.order_by(
                        MudProgramRevision.created_at.desc(), MudProgramRevision.revision.desc()
                    )
                ).scalars()
            )

    def properties_for_program(
        self, revision_id: str, *, session: Session | None = None
    ) -> list[MudProgramProperty]:
        with self._session(session) as active:
            return list(
                active.execute(
                    select(MudProgramProperty)
                    .where(MudProgramProperty.program_revision_id == revision_id)
                    .order_by(MudProgramProperty.property_key)
                ).scalars()
            )

    def save_rheology_test(
        self,
        *,
        well_id: str,
        section_id: str,
        sample_id: str,
        sample_kind: str,
        readings: Mapping[int | str, Any],
        measured_at_text: str = "",
        supersedes_test_id: str = "",
        instrument_model: str,
        instrument_geometry: str,
        created_by: str,
        mud_program_revision_id: str = "",
        measured_md: Any = None,
        measured_md_unit: str = "m",
        temperature_value: Any = None,
        temperature_unit: str = "",
        calibration_reference: str = "",
        source_reference: str = "",
        document_id: str = "",
        document_version_id: str = "",
        source_locator: Mapping[str, Any] | None = None,
        source_excerpt: str = "",
        session: Session | None = None,
    ) -> MudRheologyTest:
        actor = self._actor(created_by, "sample recorder")
        sample = str(sample_id or "").strip()
        if not sample:
            raise ValidationError("sample identity is required")
        kind = str(sample_kind or "").strip().upper()
        if kind not in {"FIELD", "LAB"}:
            raise ValidationError("sample kind must be FIELD or LAB")
        model = str(instrument_model or "").strip()
        if not model:
            raise ValidationError("viscometer model must be declared")
        geometry = str(instrument_geometry or "").strip().upper()
        if geometry not in {"FANN_R1_B1", "DECLARED_OTHER"}:
            raise ValidationError(
                "instrument geometry must be explicit", allowed=["FANN_R1_B1", "DECLARED_OTHER"]
            )
        if not readings:
            raise ValidationError("at least two raw readings are required")
        if len(readings) < 2:
            raise ValidationError("at least two raw readings are required")
        parsed: dict[int, float] = {}
        supported = {30, 60, 100, 200, 300, 600}
        for raw_rpm, raw_value in readings.items():
            rpm = int(raw_rpm)
            if rpm not in supported:
                raise ValidationError(
                    "only declared 30/60/100/200/300/600 rpm speeds are supported in V1", rpm=rpm
                )
            if rpm in parsed:
                raise ValidationError("duplicate RPM row", rpm=rpm)
            reading = _finite(raw_value, f"{rpm} rpm dial reading")
            if reading < 0:
                raise ValidationError("raw dial reading cannot be negative", rpm=rpm)
            parsed[rpm] = reading
        measured_md_m = self._normalize_md(measured_md, measured_md_unit, "sample measured MD")
        measured_at_value = str(measured_at_text or "").strip()
        if measured_at_value:
            try:
                measured_at = datetime.fromisoformat(measured_at_value)
            except ValueError as exc:
                raise ValidationError(
                    "measurement timestamp must be ISO-8601 date/time with explicit timezone"
                ) from exc
            if measured_at.tzinfo is None:
                raise ValidationError("measurement timestamp requires an explicit timezone offset")
        else:
            measured_at = None
        temperature = (
            None
            if temperature_value in (None, "")
            else _finite(temperature_value, "sample temperature")
        )
        temp_unit = str(temperature_unit or "").strip()
        if temperature is not None and temp_unit not in {"degC", "degF"}:
            raise ValidationError("sample temperature requires explicit degC or degF unit")
        if temperature is None and temp_unit:
            raise ValidationError(
                "temperature unit without a measured temperature is not permitted"
            )
        with self._session(session) as active:
            self._check_scope(active, str(well_id), str(section_id))
            program_id = str(mud_program_revision_id or "").strip()
            if program_id:
                program = active.get(MudProgramRevision, program_id)
                if (
                    program is None
                    or program.well_id != well_id
                    or program.section_id != section_id
                ):
                    raise ValidationError(
                        "selected Mud Program revision does not match sample scope"
                    )
            source = self._source_snapshot(
                active,
                document_id=document_id,
                document_version_id=document_version_id,
                source_reference=source_reference,
                locator=source_locator,
                excerpt=source_excerpt,
                require_source=True,
            )
            supersedes_id = str(supersedes_test_id or "").strip()
            superseded_test = active.get(MudRheologyTest, supersedes_id) if supersedes_id else None
            if supersedes_id and (
                superseded_test is None
                or not superseded_test.is_current
                or superseded_test.well_id != well_id
                or superseded_test.section_id != section_id
            ):
                raise ValidationError(
                    "corrected rheology test must supersede a current test in the same scope"
                )
            if superseded_test is not None:
                superseded_test.is_current = False
            row = MudRheologyTest(
                id=new_id("mudtest"),
                well_id=str(well_id),
                section_id=str(section_id),
                mud_program_revision_id=program_id or None,
                sample_id=sample,
                sample_kind=kind,
                measured_at=measured_at,
                measured_md_m=measured_md_m,
                instrument_model=model,
                instrument_geometry=geometry,
                conversion_basis=(
                    "FANN_R1_B1: shear rate 1.703 s-1/rpm and stress 0.5107 Pa/dial"
                    if geometry == "FANN_R1_B1"
                    else "RAW_ONLY_NO_CONVERSION_BASIS"
                ),
                calibration_reference=str(calibration_reference or "").strip(),
                temperature_value=temperature,
                temperature_unit=temp_unit,
                source_reference=source["source_reference"],
                document_id=source["document_id"],
                document_version_id=source["document_version_id"],
                source_sha256=source["source_sha256"],
                source_locator=source["source_locator"],
                source_excerpt=source["source_excerpt"],
                source_state=source["source_state"],
                review_status="UNREVIEWED",
                created_by=actor,
                supersedes_id=supersedes_id or None,
                is_current=True,
                provenance=[
                    {
                        "kind": "mud_rheology_sample",
                        "source_reference": source["source_reference"],
                        "document_id": source["document_id"],
                        "document_version_id": source["document_version_id"],
                        "sha256": source["source_sha256"],
                        "locator": source["source_locator"],
                        "source_state": source["source_state"],
                    }
                ],
            )
            active.add(row)
            active.flush()
            for rpm, reading in parsed.items():
                active.add(
                    MudRheologyReading(
                        id=new_id("mudread"),
                        test_id=row.id,
                        rpm=rpm,
                        dial_reading=reading,
                        unit="dial unit",
                    )
                )
            return row

    def review_rheology_test(
        self, test_id: str, *, decision: str, actor: str, session: Session | None = None
    ) -> MudRheologyTest:
        reviewer = self._actor(actor, "rheology value-review attribution")
        target = str(decision or "").strip().upper()
        if target not in {"VALUE_ACCEPTED", "REVIEW_REQUIRED"}:
            raise ValidationError("invalid rheology review decision")
        with self._session(session) as active:
            test = active.get(MudRheologyTest, str(test_id))
            if test is None:
                raise ValidationError("unknown Mud rheology test")
            if test.review_status != "UNREVIEWED":
                raise ValidationError(
                    "rheology review is one-shot; create a superseding test revision to correct a decision"
                )
            test.review_status = target
            test.reviewed_by = reviewer
            return test

    def calculate_rheology(
        self, test_id: str, *, model: str, created_by: str, session: Session | None = None
    ) -> tuple[Calculation, RheologyFit, bool]:
        actor = self._actor(created_by, "calculation recorder")
        with self._session(session) as active:
            test = active.get(MudRheologyTest, str(test_id))
            if test is None:
                raise ValidationError("unknown Mud rheology test", test_id=test_id)
            reading_rows = list(
                active.execute(
                    select(MudRheologyReading)
                    .where(MudRheologyReading.test_id == test.id)
                    .order_by(MudRheologyReading.rpm.desc())
                ).scalars()
            )
            raw = {int(row.rpm): float(row.dial_reading) for row in reading_rows}
            fit = fit_rheology(
                raw,
                model=model,
                instrument_geometry=test.instrument_geometry,
                instrument_model=test.instrument_model,
            )
            provenance = [
                {
                    "kind": "mud_rheology_test",
                    "test_id": test.id,
                    "well_id": test.well_id,
                    "section_id": test.section_id,
                    "mud_program_revision_id": test.mud_program_revision_id,
                    "source_reference": test.source_reference,
                    "document_id": test.document_id,
                    "document_version_id": test.document_version_id,
                    "sha256": test.source_sha256,
                    "locator": test.source_locator,
                    "source_state": test.source_state,
                    "review_status": test.review_status,
                }
            ]
            row, created = EngineeringRepository(active).record_calculation(
                method_id=fit.method_id,
                method_version=fit.method_version,
                calculation_type="mud_rheology_fit",
                record_state=RecordState.ACTUAL,
                well_id=test.well_id,
                section_id=test.section_id,
                inputs={
                    "mud_rheology_test_id": test.id,
                    "mud_program_revision_id": test.mud_program_revision_id,
                    "sample_id": test.sample_id,
                    "sample_kind": test.sample_kind,
                    "instrument_model": test.instrument_model,
                    "instrument_geometry": test.instrument_geometry,
                    "conversion_basis": test.conversion_basis,
                    "raw_readings": [
                        {"rpm": rpm, "dial_reading": value, "unit": "dial unit"}
                        for rpm, value in sorted(raw.items(), reverse=True)
                    ],
                    "temperature": {
                        "value": test.temperature_value,
                        "unit": test.temperature_unit,
                        "used_in_fit": False,
                    },
                },
                outputs=fit.to_dict(),
                assumptions=list(fit.assumptions),
                validation={
                    "execution_status": "EXECUTED",
                    "input_validation_status": "PASS",
                    "qualification_status": fit.qualification_status,
                    "approval_status": "NOT_REQUESTED",
                    "field_use_authorization": "NOT_AUTHORIZED",
                    "measurement_review_status": test.review_status,
                    "source_state": test.source_state,
                    "warnings": list(fit.warnings),
                },
                provenance=provenance,
                origin=KnowledgeOrigin.DERIVED.value,
                status=CalculationStatus.COMPUTED,
                triggered_by="engineering.mud_rheology_fit",
                created_by=actor,
                attributes={
                    "mud_rheology_test_id": test.id,
                    "mud_program_revision_id": test.mud_program_revision_id,
                    "execution_status": "EXECUTED",
                    "qualification_status": fit.qualification_status,
                    "approval_status": "NOT_REQUESTED",
                    "field_use_authorization": "NOT_AUTHORIZED",
                },
            )
            return row, fit, created

    def list_rheology_tests(
        self, *, well_id: str, section_id: str = "", session: Session | None = None
    ) -> list[MudRheologyTest]:
        with self._session(session) as active:
            query = select(MudRheologyTest).where(MudRheologyTest.well_id == well_id)
            if section_id:
                query = query.where(MudRheologyTest.section_id == section_id)
            return list(active.execute(query.order_by(MudRheologyTest.created_at.desc())).scalars())

    def list_hydraulic_cases(
        self, *, well_id: str, section_id: str = "", session: Session | None = None
    ) -> list[HydraulicCase]:
        with self._session(session) as active:
            query = select(HydraulicCase).where(HydraulicCase.well_id == well_id)
            if section_id:
                query = query.where(HydraulicCase.section_id == section_id)
            return list(
                active.execute(
                    query.order_by(HydraulicCase.created_at.desc(), HydraulicCase.revision.desc())
                ).scalars()
            )

    def calculate_hydraulic_case(
        self,
        *,
        well_id: str,
        section_id: str,
        title: str,
        mud_program_revision_id: str,
        revise_case_id: str = "",
        flow_rate: Any,
        flow_rate_unit: str,
        rheology_model: str,
        bottom_tvd: Any,
        depth_unit: str,
        segments: Sequence[Mapping[str, Any]],
        bit_nozzles_mm: Sequence[Any],
        nozzle_discharge_coefficient: Any,
        created_by: str,
        dynamic_viscosity: Any = None,
        dynamic_viscosity_unit: str = "Pa.s",
        rheology_calculation_id: str = "",
        rheology_test_id: str = "",
        bha_report_id: str = "",
        bit_record_id: str = "",
        surface_pressure_loss: Any = None,
        pressure_unit: str = "Pa",
        pump_max_pressure: Any = None,
        pump_max_flow: Any = None,
        pump_max_flow_unit: str = "m3/s",
        source_reference: str = "",
        session: Session | None = None,
    ) -> tuple[HydraulicCase, HydraulicsResult, bool]:
        actor = self._actor(created_by, "hydraulic case author")
        title_value = str(title or "").strip()
        if not title_value:
            raise ValidationError("hydraulic case title is required")
        case_source_reference = str(source_reference or "").strip()
        if not case_source_reference:
            raise ValidationError(
                "hydraulic case requires an explicit source for entered operating/pump/bit data"
            )
        flow = _unit_convert(flow_rate, flow_rate_unit, _FLOW_TO_M3_S, "flow rate")
        tvd = _unit_convert(bottom_tvd, depth_unit, {"m": 1.0, "ft": 0.3048}, "bottom TVD")
        pressure_factors = _PRESSURE_TO_PA
        surface_loss_pa = (
            None
            if surface_pressure_loss in (None, "")
            else _unit_convert(
                surface_pressure_loss,
                pressure_unit,
                pressure_factors,
                "surface-system pressure loss",
            )
        )
        pump_pressure_pa = (
            None
            if pump_max_pressure in (None, "")
            else _unit_convert(
                pump_max_pressure, pressure_unit, pressure_factors, "pump pressure limit"
            )
        )
        pump_flow_m3_s = (
            None
            if pump_max_flow in (None, "")
            else _unit_convert(pump_max_flow, pump_max_flow_unit, _FLOW_TO_M3_S, "pump flow limit")
        )
        with self._session(session) as active:
            self._check_scope(active, str(well_id), str(section_id))
            previous_case_id = str(revise_case_id or "").strip()
            previous_case = (
                active.get(HydraulicCase, previous_case_id) if previous_case_id else None
            )
            if previous_case_id and (
                previous_case is None
                or not previous_case.is_current
                or previous_case.well_id != well_id
                or previous_case.section_id != section_id
            ):
                raise ValidationError(
                    "hydraulic revision must supersede a current case in the same well and section"
                )
            program = active.get(MudProgramRevision, str(mud_program_revision_id))
            if program is None or program.well_id != well_id or program.section_id != section_id:
                raise ValidationError(
                    "hydraulic case must select an exact Mud Program revision from the same well/section"
                )
            if program.review_status != "APPROVED":
                # Draft values may be used for engineering what-if work, but qualification remains explicit.
                pass
            properties = list(
                active.execute(
                    select(MudProgramProperty).where(
                        MudProgramProperty.program_revision_id == program.id
                    )
                ).scalars()
            )
            density_property = next(
                (
                    row
                    for row in properties
                    if row.property_key == "mud_density" and row.target_value is not None
                ),
                None,
            )
            if density_property is None:
                raise ValidationError(
                    "selected Mud Program revision has no explicit mud_density target"
                )
            density_factors = {"kg/m3": 1.0, "ppg": 119.826427316}
            density = _unit_convert(
                density_property.target_value, density_property.unit, density_factors, "mud density"
            )
            model = str(rheology_model or "").strip().upper()
            fit_calculation: Calculation | None = None
            fit_test: MudRheologyTest | None = None
            dynamic_mu: float | None = None
            plastic_mu: float | None = None
            yield_pa: float | None = None
            consistency: float | None = None
            exponent: float | None = None
            warnings: list[str] = []
            if program.source_state != "REGISTERED_VERSION_UNVERIFIED":
                warnings.append(
                    "Mud Program source is a declared reference, not a verified registered DocumentVersion."
                )
            if program.review_status != "APPROVED":
                warnings.append(
                    f"Selected Mud Program review state is {program.review_status}; no approval is implied."
                )
            if not program.is_current:
                warnings.append(
                    "Selected Mud Program revision is superseded; this case preserves that exact historical revision."
                )
            if density_property.source_state != "REGISTERED_VERSION_UNVERIFIED":
                warnings.append(
                    "Mud density target source is not an exact registered DocumentVersion."
                )
            if model == "NEWTONIAN":
                viscosity_value = dynamic_viscosity
                viscosity_unit = dynamic_viscosity_unit
                if viscosity_value in (None, ""):
                    viscosity_property = next(
                        (
                            row
                            for row in properties
                            if row.property_key == "dynamic_viscosity"
                            and row.target_value is not None
                        ),
                        None,
                    )
                    if viscosity_property is None:
                        raise ValidationError(
                            "Newtonian case requires dynamic viscosity input or Mud Program dynamic_viscosity target"
                        )
                    viscosity_value, viscosity_unit = (
                        viscosity_property.target_value,
                        viscosity_property.unit,
                    )
                    if viscosity_property.source_state != "REGISTERED_VERSION_UNVERIFIED":
                        warnings.append("Dynamic viscosity target source is unverified.")
                dynamic_mu = _unit_convert(
                    viscosity_value,
                    viscosity_unit,
                    {"Pa.s": 1.0, "cP": 0.001, "mPa.s": 0.001},
                    "dynamic viscosity",
                )
            elif model in {"BINGHAM_PLASTIC", "POWER_LAW", "HERSCHEL_BULKLEY"}:
                calculation = (
                    active.get(Calculation, str(rheology_calculation_id))
                    if rheology_calculation_id
                    else None
                )
                if calculation is None or not calculation.method_id.startswith("mud.rheology."):
                    raise ValidationError(
                        "non-Newtonian hydraulics requires an exact persisted Mud rheology calculation"
                    )
                if calculation.well_id != well_id or calculation.section_id != section_id:
                    raise ValidationError(
                        "rheology calculation does not match hydraulic case scope"
                    )
                if model != str((calculation.outputs or {}).get("model", "")).upper():
                    # fit outputs model keys are stable strings; legacy two-point Bingham has a separate marker.
                    legacy = (
                        calculation.method_id == "mud.rheology.bingham_600_300"
                        and model == "BINGHAM_PLASTIC"
                    )
                    if not legacy:
                        raise ValidationError(
                            "selected hydraulic rheology model does not match exact rheology calculation"
                        )
                fit_calculation = calculation
                if rheology_test_id:
                    fit_test = active.get(MudRheologyTest, str(rheology_test_id))
                    if (
                        fit_test is None
                        or fit_test.well_id != well_id
                        or fit_test.section_id != section_id
                    ):
                        raise ValidationError(
                            "rheology test link does not match hydraulic case scope"
                        )
                else:
                    linked_test = str(
                        (calculation.attributes or {}).get("mud_rheology_test_id") or ""
                    ).strip()
                    if linked_test:
                        fit_test = active.get(MudRheologyTest, linked_test)
                outputs = calculation.outputs or {}
                parameters = outputs.get("parameters") or {}
                if model == "BINGHAM_PLASTIC":
                    pv = parameters.get("plastic_viscosity", {}).get("value")
                    yp = parameters.get("yield_point", {}).get("value")
                    if pv is None:
                        pv = (outputs.get("plastic_viscosity") or {}).get("value")
                    if yp is None:
                        yp = (outputs.get("yield_point") or {}).get("value")
                    if pv is None or yp is None:
                        raise ValidationError("selected Bingham result does not contain PV and YP")
                    plastic_mu = _finite(pv, "Bingham PV") * 0.001
                    yield_pa = _finite(yp, "Bingham yield point") * 0.5107
                elif model == "POWER_LAW":
                    consistency = parameters.get("consistency_index", {}).get("value")
                    exponent = parameters.get("flow_behavior_index", {}).get("value")
                else:
                    consistency = parameters.get("consistency_index", {}).get("value")
                    exponent = parameters.get("flow_behavior_index", {}).get("value")
                    yield_pa = parameters.get("yield_stress", {}).get("value")
                if model in {"POWER_LAW", "HERSCHEL_BULKLEY"} and (
                    consistency is None or exponent is None
                ):
                    raise ValidationError(
                        "selected fit does not contain required K and n parameters"
                    )
                validation = calculation.validation or {}
                if validation.get("qualification_status", "NOT_QUALIFIED") != "QUALIFIED":
                    warnings.append(
                        "Linked rheology calculation is not qualified; hydraulic results inherit that boundary."
                    )
                if fit_test and fit_test.review_status != "VALUE_ACCEPTED":
                    warnings.append(
                        "Raw rheology values have not been accepted by a declared reviewer."
                    )
                if fit_test and fit_test.source_state != "REGISTERED_VERSION_UNVERIFIED":
                    warnings.append("Rheology sample source remains a free-text declaration.")
            else:
                raise ValidationError("unsupported hydraulic rheology model", model=model)

            fluid = HydraulicFluid(
                model=model,
                density_kg_m3=density,
                dynamic_viscosity_pa_s=dynamic_mu,
                plastic_viscosity_pa_s=plastic_mu,
                yield_stress_pa=yield_pa,
                consistency_pa_s_n=None if consistency is None else float(consistency),
                flow_behavior_index=None if exponent is None else float(exponent),
            )
            normalized_segments: list[dict[str, Any]] = []
            segment_sources: list[dict[str, Any]] = []
            bha_report = active.get(BhaReport, str(bha_report_id)) if bha_report_id else None
            bit_record = active.get(BitRecord, str(bit_record_id)) if bit_record_id else None
            if bha_report_id and (bha_report is None or bha_report.well_id != well_id):
                raise ValidationError("selected BHA report does not belong to hydraulic well")
            if bit_record_id and (bit_record is None or bit_record.well_id != well_id):
                raise ValidationError("selected Bit record does not belong to hydraulic well")
            for sequence, raw_segment in enumerate(segments, start=1):
                if not isinstance(raw_segment, Mapping):
                    raise ValidationError(
                        "hydraulic flow segments must be input mappings", sequence=sequence
                    )
                kind = str(raw_segment.get("kind") or "").strip().upper()
                length_value = (
                    None
                    if raw_segment.get("length") in (None, "")
                    else _unit_convert(
                        raw_segment.get("length"),
                        str(raw_segment.get("length_unit") or "m"),
                        _LENGTH_TO_M,
                        f"segment {sequence} length",
                    )
                )
                segment: dict[str, Any] = {
                    "kind": kind,
                    "label": str(raw_segment.get("label") or "").strip(),
                }
                component_id = str(raw_segment.get("bha_component_id") or "").strip()
                component: BhaComponent | None = None
                if component_id:
                    component = active.get(BhaComponent, component_id)
                    if component is None or component.well_id != well_id:
                        raise ValidationError(
                            "BHA component source does not belong to hydraulic well",
                            component_id=component_id,
                        )
                    if component.section_id and component.section_id != section_id:
                        raise ValidationError(
                            "BHA component source belongs to a different section",
                            component_id=component_id,
                        )
                    if bha_report and component.bha_report_id != bha_report.id:
                        raise ValidationError(
                            "BHA component is not part of selected exact BHA report"
                        )
                    reported_length = None
                    if component.length_value is not None:
                        reported_length = _unit_convert(
                            component.length_value,
                            component.length_unit,
                            _LENGTH_TO_M,
                            "BHA component reported length",
                        )
                    if (
                        length_value is not None
                        and reported_length is not None
                        and not math.isclose(
                            length_value, reported_length, rel_tol=1e-6, abs_tol=1e-6
                        )
                    ):
                        raise ValidationError(
                            "entered segment length conflicts with selected BHA component record",
                            component_id=component.id,
                        )
                    if length_value is None:
                        length_value = reported_length
                    if not segment["label"]:
                        segment["label"] = (
                            component.source_label
                            or component.component_type
                            or f"BHA component {component.id}"
                        )
                    if kind == "PIPE" and raw_segment.get("pipe_internal_diameter") in (None, ""):
                        if component.id_value is None:
                            raise ValidationError(
                                "selected BHA component has no reported ID; enter a separately sourced pipe ID"
                            )
                        segment["pipe_internal_diameter_m"] = _unit_convert(
                            component.id_value, component.id_unit, _LENGTH_TO_M, "BHA component ID"
                        )
                    if kind == "ANNULUS" and raw_segment.get("annulus_inner_diameter") in (
                        None,
                        "",
                    ):
                        if component.od_value is None:
                            raise ValidationError(
                                "selected BHA component has no reported OD; enter a separately sourced annular inner diameter"
                            )
                        segment["annulus_inner_diameter_m"] = _unit_convert(
                            component.od_value, component.od_unit, _LENGTH_TO_M, "BHA component OD"
                        )
                    doc_version = (
                        active.get(DocumentVersion, component.document_version_id)
                        if component.document_version_id
                        else None
                    )
                    source_reference_segment = (
                        f"BhaComponent:{component.id} ({component.source_label})"
                    )
                    source_sha = doc_version.sha256 if doc_version else None
                    component_source_state = (
                        "REGISTERED_VERSION_UNVERIFIED"
                        if doc_version
                        else "EXISTING_RECORD_WITHOUT_VERSION"
                    )
                else:
                    source_reference_segment = str(
                        raw_segment.get("source_reference") or ""
                    ).strip()
                    source_sha = None
                    if not source_reference_segment:
                        raise ValidationError(
                            "each geometry segment requires an exact BHA component link or declared source reference",
                            sequence=sequence,
                        )
                if kind == "PIPE":
                    if raw_segment.get("pipe_internal_diameter") not in (None, ""):
                        segment["pipe_internal_diameter_m"] = _unit_convert(
                            raw_segment["pipe_internal_diameter"],
                            str(raw_segment.get("diameter_unit") or "m"),
                            _LENGTH_TO_M,
                            f"segment {sequence} pipe ID",
                        )
                elif kind == "ANNULUS":
                    if raw_segment.get("annulus_inner_diameter") not in (None, ""):
                        segment["annulus_inner_diameter_m"] = _unit_convert(
                            raw_segment["annulus_inner_diameter"],
                            str(raw_segment.get("diameter_unit") or "m"),
                            _LENGTH_TO_M,
                            f"segment {sequence} annulus ID",
                        )
                    if raw_segment.get("annulus_outer_diameter") not in (None, ""):
                        segment["annulus_outer_diameter_m"] = _unit_convert(
                            raw_segment["annulus_outer_diameter"],
                            str(raw_segment.get("diameter_unit") or "m"),
                            _LENGTH_TO_M,
                            f"segment {sequence} annulus OD",
                        )
                else:
                    raise ValidationError("segment kind must be PIPE or ANNULUS", sequence=sequence)
                if length_value is None:
                    raise ValidationError(
                        "segment length is required unless the selected BHA component reports it",
                        sequence=sequence,
                    )
                segment["length_m"] = length_value
                segment["source_reference"] = source_reference_segment
                segment["source_sha256"] = source_sha
                segment["bha_component_id"] = component.id if component else None
                segment_sources.append(
                    {
                        "segment_sequence": sequence,
                        "segment_kind": kind,
                        "source_reference": source_reference_segment,
                        "component_id": component.id if component else None,
                        "document_version_id": component.document_version_id if component else None,
                        "sha256": source_sha,
                        "source_state": component_source_state
                        if component
                        else "UNVERIFIED_DECLARATION",
                        "origin": component.origin if component else "MANUAL",
                        "record_state": component.record_state if component else "PLANNED_INPUT",
                    }
                )
                segment["md_top_m"] = self._normalize_md(
                    raw_segment.get("md_top"),
                    str(raw_segment.get("depth_unit") or "m"),
                    f"segment {sequence} MD top",
                )
                segment["md_bottom_m"] = self._normalize_md(
                    raw_segment.get("md_bottom"),
                    str(raw_segment.get("depth_unit") or "m"),
                    f"segment {sequence} MD bottom",
                )
                segment["tvd_bottom_m"] = self._normalize_md(
                    raw_segment.get("tvd_bottom"),
                    str(raw_segment.get("depth_unit") or "m"),
                    f"segment {sequence} TVD bottom",
                )
                normalized_segments.append(segment)
            nozzle_values = [_finite(value, "nozzle diameter") for value in bit_nozzles_mm]
            nozzle_source = str(case_source_reference)
            result = calculate_hydraulics(
                flow_rate_m3_s=flow,
                fluid=fluid,
                segments=normalized_segments,
                bottom_tvd_m=tvd,
                bit_nozzles_mm=nozzle_values,
                nozzle_discharge_coefficient=nozzle_discharge_coefficient,
                surface_pressure_loss_pa=surface_loss_pa,
                pump_max_pressure_pa=pump_pressure_pa,
                pump_max_flow_m3_s=pump_flow_m3_s,
            )
            warnings.extend(result.warnings)
            if previous_case is not None:
                previous_case.is_current = False
            parent = HydraulicCase(
                id=new_id("hydcase"),
                series_id=previous_case.series_id if previous_case else new_id("hydcaseseries"),
                revision=previous_case.revision + 1 if previous_case else 1,
                is_current=True,
                supersedes_id=previous_case.id if previous_case else None,
                well_id=str(well_id),
                section_id=str(section_id),
                title=title_value,
                mud_program_revision_id=program.id,
                rheology_test_id=fit_test.id if fit_test else (str(rheology_test_id) or None),
                rheology_calculation_id=fit_calculation.id if fit_calculation else None,
                bha_report_id=bha_report.id if bha_report else None,
                bit_record_id=bit_record.id if bit_record else None,
                flow_rate_m3_s=flow,
                mud_density_kg_m3=density,
                rheology_model=model,
                dynamic_viscosity_pa_s=dynamic_mu,
                plastic_viscosity_pa_s=plastic_mu,
                yield_stress_pa=yield_pa,
                consistency_pa_s_n=None if consistency is None else float(consistency),
                flow_behavior_index=None if exponent is None else float(exponent),
                bit_nozzles_mm=nozzle_values,
                nozzle_discharge_coefficient=_finite(
                    nozzle_discharge_coefficient, "nozzle discharge coefficient"
                ),
                tvd_bottom_m=tvd,
                pump_max_pressure_pa=pump_pressure_pa,
                pump_max_flow_m3_s=pump_flow_m3_s,
                surface_pressure_loss_pa=surface_loss_pa,
                source_reference=case_source_reference,
                source_state="REGISTERED_DEPENDENCIES_AND_DECLARED_INPUTS",
                review_status="DRAFT",
                created_by=actor,
                assumptions=list(result.assumptions),
                warnings=warnings,
                outputs=result.to_dict(),
                execution_status="EXECUTED",
                qualification_status="NOT_QUALIFIED",
                attributes={
                    "mud_program_revision_id": program.id,
                    "mud_program_series_id": program.series_id,
                    "mud_program_revision_number": program.revision,
                    "mud_program_current_at_calculation": bool(program.is_current),
                    "rheology_calculation_id": fit_calculation.id if fit_calculation else None,
                    "bha_report_id": bha_report.id if bha_report else None,
                    "bit_record_id": bit_record.id if bit_record else None,
                    "segment_sources": segment_sources,
                    "nozzle_count": len(nozzle_values),
                    "nozzle_source_reference": nozzle_source,
                    "execution_status": "EXECUTED",
                    "input_validation_status": "PASS",
                    "qualification_status": "NOT_QUALIFIED",
                    "approval_status": "NOT_REQUESTED",
                    "field_use_authorization": "NOT_AUTHORIZED",
                },
            )
            active.add(parent)
            active.flush()
            for sequence, (segment, computed) in enumerate(
                zip(normalized_segments, result.segments, strict=True), start=1
            ):
                active.add(
                    HydraulicCaseSegment(
                        id=new_id("hydsegment"),
                        hydraulic_case_id=parent.id,
                        sequence=sequence,
                        segment_kind=segment["kind"],
                        label=segment["label"],
                        bha_component_id=segment.get("bha_component_id"),
                        length_m=segment["length_m"],
                        md_top_m=segment.get("md_top_m"),
                        md_bottom_m=segment.get("md_bottom_m"),
                        tvd_bottom_m=segment.get("tvd_bottom_m"),
                        pipe_internal_diameter_m=segment.get("pipe_internal_diameter_m"),
                        annulus_inner_diameter_m=segment.get("annulus_inner_diameter_m"),
                        annulus_outer_diameter_m=segment.get("annulus_outer_diameter_m"),
                        source_reference=segment["source_reference"],
                        source_sha256=segment.get("source_sha256"),
                        flow_area_m2=computed.flow_area_m2,
                        average_velocity_m_s=computed.average_velocity_m_s,
                        reynolds_number=computed.reynolds_number,
                        flow_regime=computed.flow_regime,
                        friction_pressure_drop_pa=computed.friction_pressure_drop_pa,
                        method_id=computed.friction_method,
                    )
                )
            active.flush()
            input_snapshot = {
                "hydraulic_case_id": parent.id,
                "well_id": str(well_id),
                "section_id": str(section_id),
                "mud_program_revision_id": program.id,
                "mud_program_series_id": program.series_id,
                "mud_program_revision": program.revision,
                "mud_program_is_current": bool(program.is_current),
                "rheology_model": model,
                "rheology_calculation_id": fit_calculation.id if fit_calculation else None,
                "flow_rate": {"value": flow, "unit": "m3/s"},
                "mud_density": {
                    "value": density,
                    "unit": "kg/m3",
                    "source_property_id": density_property.id,
                },
                "segments": normalized_segments,
                "bottom_tvd": {"value": tvd, "unit": "m"},
                "bit_nozzles": {
                    "diameters_mm": nozzle_values,
                    "discharge_coefficient": parent.nozzle_discharge_coefficient,
                },
                "bha_report_id": bha_report.id if bha_report else None,
                "bit_record_id": bit_record.id if bit_record else None,
            }
            provenance = [
                {
                    "kind": "mud_program_revision",
                    "id": program.id,
                    "revision": program.revision,
                    "source_reference": program.source_reference,
                    "document_version_id": program.document_version_id,
                    "sha256": program.source_sha256,
                    "source_state": program.source_state,
                },
                *(
                    [
                        {
                            "kind": "mud_rheology_calculation",
                            "id": fit_calculation.id,
                            "method_id": fit_calculation.method_id,
                            "qualification_status": (fit_calculation.validation or {}).get(
                                "qualification_status"
                            ),
                        }
                    ]
                    if fit_calculation
                    else []
                ),
                *[{"kind": "hydraulic_geometry_segment", **item} for item in segment_sources],
            ]
            calculation, _calculation_created = EngineeringRepository(active).record_calculation(
                method_id=result.method_id,
                method_version=result.method_version,
                calculation_type="drilling_hydraulics_laminar",
                record_state=RecordState.PLANNED,
                well_id=str(well_id),
                section_id=str(section_id),
                inputs=input_snapshot,
                outputs=result.to_dict(),
                assumptions=list(result.assumptions),
                validation={
                    "execution_status": "EXECUTED",
                    "input_validation_status": "PASS",
                    "qualification_status": "NOT_QUALIFIED",
                    "approval_status": "NOT_REQUESTED",
                    "field_use_authorization": "NOT_AUTHORIZED",
                    "warnings": warnings,
                    "flow_regime_scope": "LAMINAR_ONLY",
                },
                provenance=provenance,
                origin=KnowledgeOrigin.DERIVED.value,
                status=CalculationStatus.COMPUTED,
                triggered_by="engineering.hydraulics_v1",
                created_by=actor,
                attributes={
                    "hydraulic_case_id": parent.id,
                    "mud_program_revision_id": program.id,
                    "rheology_calculation_id": fit_calculation.id if fit_calculation else None,
                    "qualification_status": "NOT_QUALIFIED",
                },
            )
            parent.calculation_id = calculation.id
            return parent, result, True

    @staticmethod
    def export_case_payload(
        case: HydraulicCase, segments: Sequence[HydraulicCaseSegment]
    ) -> dict[str, Any]:
        return {
            "case_id": case.id,
            "series_id": case.series_id,
            "revision": case.revision,
            "well_id": case.well_id,
            "section_id": case.section_id,
            "mud_program_revision_id": case.mud_program_revision_id,
            "rheology_test_id": case.rheology_test_id,
            "rheology_calculation_id": case.rheology_calculation_id,
            "bha_report_id": case.bha_report_id,
            "bit_record_id": case.bit_record_id,
            "inputs": {
                "flow_rate_m3_s": case.flow_rate_m3_s,
                "mud_density_kg_m3": case.mud_density_kg_m3,
                "rheology_model": case.rheology_model,
                "dynamic_viscosity_pa_s": case.dynamic_viscosity_pa_s,
                "plastic_viscosity_pa_s": case.plastic_viscosity_pa_s,
                "yield_stress_pa": case.yield_stress_pa,
                "consistency_pa_s_n": case.consistency_pa_s_n,
                "flow_behavior_index": case.flow_behavior_index,
                "bit_nozzles_mm": case.bit_nozzles_mm,
                "nozzle_discharge_coefficient": case.nozzle_discharge_coefficient,
                "tvd_bottom_m": case.tvd_bottom_m,
                "pump_max_pressure_pa": case.pump_max_pressure_pa,
                "pump_max_flow_m3_s": case.pump_max_flow_m3_s,
                "surface_pressure_loss_pa": case.surface_pressure_loss_pa,
            },
            "segments": [
                {
                    "sequence": row.sequence,
                    "kind": row.segment_kind,
                    "label": row.label,
                    "length_m": row.length_m,
                    "md_top_m": row.md_top_m,
                    "md_bottom_m": row.md_bottom_m,
                    "tvd_bottom_m": row.tvd_bottom_m,
                    "pipe_internal_diameter_m": row.pipe_internal_diameter_m,
                    "annulus_inner_diameter_m": row.annulus_inner_diameter_m,
                    "annulus_outer_diameter_m": row.annulus_outer_diameter_m,
                    "bha_component_id": row.bha_component_id,
                    "source_reference": row.source_reference,
                    "source_sha256": row.source_sha256,
                    "flow_area_m2": row.flow_area_m2,
                    "average_velocity_m_s": row.average_velocity_m_s,
                    "reynolds_number": row.reynolds_number,
                    "flow_regime": row.flow_regime,
                    "pressure_drop_pa": row.friction_pressure_drop_pa,
                    "method_id": row.method_id,
                }
                for row in segments
            ],
            "outputs": case.outputs,
            "assumptions": case.assumptions,
            "warnings": case.warnings,
            "execution_status": case.execution_status,
            "qualification_status": case.qualification_status,
            "approval_status": "NOT_REQUESTED",
            "field_use_authorization": "NOT_AUTHORIZED",
            "review_status": case.review_status,
            "created_by": case.created_by,
            "source_reference": case.source_reference,
            "source_state": case.source_state,
        }
