"""The engineering application service: promoted records in, a citable engineering number out.

``calculation`` and ``calculation_input`` have had a write method since the engineering phase and no
production caller: every invocation of
:meth:`~drilling_intelligence.engineering.repository.EngineeringRepository.record_calculation` lived in a
test, so the table that is supposed to answer *"what backs this number"* could only ever hold numbers a
test had put there.  This module is the missing half - the production path that turns records the platform
already promoted from real documents into a stored engineering result.

**Why lost-time roll-up, and not plan-versus-actual.**  The obvious candidate was the variance
``EngineeringRepository.plan_actual_summary`` already computes, and it was rejected on the data model
rather than on taste.  A variance needs both halves to be evidence-bearing, and they are not:
``well_section`` - the actual half - has no ``provenance``, ``document_id`` or ``document_version_id``
column at all, and the planned half's ``program_target`` carries a provenance blob but no document-version
foreign key.  A calculation built on those two sides could not say which document version it depended on,
which makes the stale-dependency half of ADR-0016 unanswerable: superseding the source would leave the
change-impact report claiming the result was still current.  ``npt_record`` is the one quantity in this
database that arrives through the real path - parse, extract, promote - carrying ``document_version_id``
and its own provenance per row, so it is the only one whose dependency edges can honestly go stale.

**What is computed.**  Addition, and nothing else.  The hours a well lost are the sum of the hours its
promoted NPT rows state; there is no model, no rate, no distribution and no estimate of a row that never
said how long it took.  That last point is the rule the rest of this platform already follows
(:meth:`~drilling_intelligence.operations.repository.OperationsRepository.npt_totals`): a row with no
duration is *counted and reported*, never read as zero, because "this well lost 59.25 hours" and "two of
its seven rows never said" are different claims and the second one must survive.

**What is deliberately absent.**  No recomputation and no invalidation.  Superseding a source document
does not rewrite, delete or re-run a stored result: the historical row keeps its inputs and its citations,
:meth:`~drilling_intelligence.engineering.repository.EngineeringRepository.calculation_impact` starts
reporting its inputs ``STALE``, and whether to re-run is an engineering decision with a method and a
reviewer (ADR-0012) that a person makes by calling this service again.  Re-running is safe precisely
because identity is content-addressed: the same rows and the same method return the stored calculation
instead of a second copy of it.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.enums import CalculationStatus, KnowledgeOrigin, RecordState
from ..core.errors import ValidationError
from ..core.hashing import sha256_text
from ..core.ids import SubjectKey, normalize_property, normalize_state
from ..core.units import UnitError, resolve_unit
from ..database.models import (
    Calculation,
    Document,
    DocumentVersion,
    NptRecord,
    SurveyRun,
    SurveyStation,
    Well,
    WellSection,
)
from ..operations.repository import OperationsRepository
from .repository import EngineeringRepository
from .trajectory import TRAJECTORY_METHOD_ID

__all__ = [
    "APPROVED_CALCULATION_METHODS",
    "NPT_ROLLUP_METHOD_ID",
    "NPT_ROLLUP_METHOD_VERSION",
    "NPT_ROLLUP_PROPERTY",
    "NPT_ROLLUP_UNIT",
    "EngineeringService",
    "execute_calculation",
]

#: The method this service applies, named so a stored row can be traced back to the code that wrote it.
NPT_ROLLUP_METHOD_ID = "npt.hours_rollup"

#: Calculation methods qualified for execution from ANY entry point. Anything else -
#: invented, remembered, or copied from a report - is refused here, so no CLI, UI, or
#: service path can run an unapproved formula.
#: - ``npt.hours_rollup`` V1 (Phase Q).
#: - ``survey.minimum_curvature`` V1: documented minimum-curvature interpolation between
#:   survey stations (see engineering/trajectory.py for the declared conventions/limits).

APPROVED_CALCULATION_METHODS = frozenset({NPT_ROLLUP_METHOD_ID, TRAJECTORY_METHOD_ID})


def execute_calculation(
    database: Any,
    *,
    well_id: str,
    method_id: str,
    inputs: Mapping[str, Any] | None = None,
    created_by: str = "system",
) -> Any:
    """Execute a calculation only when its method is in the approved registry.

    This is the single gate every entry point must go through; an unapproved method id
    is refused before any input is read, so no invented engineering formula can run.
    """
    from ..core.errors import ValidationError

    if str(method_id or "").strip() not in APPROVED_CALCULATION_METHODS:
        raise ValidationError(
            "calculation method is not approved for execution from any entry point",
            method_id=method_id,
            approved=sorted(APPROVED_CALCULATION_METHODS),
        )
    service = EngineeringService(database=database)
    if method_id == NPT_ROLLUP_METHOD_ID:
        calc, _created = service.record_npt_rollup(well_id=well_id, created_by=created_by)
        return calc
    if method_id == TRAJECTORY_METHOD_ID:
        if not isinstance(inputs, Mapping):
            raise ValidationError(
                "trajectory dispatch requires an input mapping containing stations",
                method_id=method_id,
            )
        calc, _created = service.record_trajectory_calculation(
            well_id=well_id,
            stations=list(inputs.get("stations") or []),
            north_reference=str(inputs.get("north_reference") or ""),
            datum=str(inputs.get("datum") or ""),
            vertical_section_azimuth_deg=inputs.get("vertical_section_azimuth_deg"),
            survey_run_id=str(inputs.get("survey_run_id") or ""),
            tie_in=inputs.get("tie_in"),
            created_by=created_by,
            supersedes_id=str(inputs.get("supersedes_id") or ""),
        )
        return calc
    raise ValidationError("approved calculation method has no executor", method_id=method_id)


#: Bumped when the *arithmetic* changes, never when unrelated code moves.  It is part of the identity, so
#: a new version is a new result rather than a silent edit of an old one.
NPT_ROLLUP_METHOD_VERSION = "1"

#: The property the result is about, in the vocabulary ``plan_actual_summary`` already uses for this
#: metric, so the two describe the same quantity by the same name.
NPT_ROLLUP_PROPERTY = "npt_hours"

#: ``npt_record.duration_hours`` is hours by definition of the column - this is the column's meaning
#: being stated, not a unit being assumed for a bare number.
NPT_ROLLUP_UNIT = "h"

#: How many NPT rows one roll-up will read.  A truncated read would produce a total that is wrong while
#: looking authoritative, so hitting this ceiling is an error rather than a smaller number (see
#: :meth:`EngineeringService.record_npt_rollup`).
_MAX_RECORDS = 5000

#: What this service records is derived from stored rows, not typed by a person, and ``record_calculation``
#: requires such a row to cite its evidence.
_ORIGIN = KnowledgeOrigin.DERIVED.value

#: Fixed as an audit/trigger label.  The repository deliberately excludes it, and the actor, from
#: semantic content identity so a CLI, UI or scheduled retry of the same evidence cannot create a duplicate.
_TRIGGERED_BY = "engineering.npt_rollup"


class EngineeringService:
    """Engineering results for one workspace, computed from promoted records and stored with evidence.

    Holds a *database* rather than a session, like the knowledge and operational services: every method
    takes ``session=None`` and either borrows the caller's transaction or opens and commits its own.  The
    repositories it drives never commit - that rule is what lets a caller compose a promotion and a
    roll-up into one atomic unit instead of discovering a commit in the middle of one.
    """

    def __init__(self, *, database: Any, settings: Any = None) -> None:
        if database is None:
            raise ValueError(
                "the engineering service needs the registry database; there is no fallback to files"
            )
        self.database = database
        self.settings = settings

    @classmethod
    def for_workspace(cls, workspace: Any) -> EngineeringService:
        """Wire the service to an opened workspace (the CLI uses this)."""
        return cls(database=workspace.database, settings=getattr(workspace, "settings", None))

    # -- sessions -------------------------------------------------------------
    @contextmanager
    def _session(self, session: Session | None) -> Iterator[Session]:
        """Borrow the caller's session, or own the transaction.  The operational service's rule,
        kept identical here so composing a promotion and a roll-up gives one transaction."""
        if session is not None:
            yield session
            return
        with self.database.session() as own:
            try:
                yield own
                own.commit()
            except Exception:
                own.rollback()
                raise

    # -- lost-time roll-up ----------------------------------------------------
    def record_trajectory_calculation(
        self,
        *,
        well_id: str,
        stations: list[dict[str, Any]],
        north_reference: str = "grid",
        datum: str = "",
        vertical_section_azimuth_deg: float | None = None,
        survey_run_id: str = "",
        tie_in: Mapping[str, Any] | None = None,
        created_by: str = "system",
        supersedes_id: str = "",
        session: Session | None = None,
    ) -> tuple[Calculation, bool]:
        """Persist a method-versioned minimum-curvature result and its exact survey snapshot.

        If ``survey_run_id`` is supplied, every station must identify a row in that exact run.
        The run and original station values are preserved beside the editable calculation inputs;
        promoted source rows are never changed by trajectory editing.
        """
        from .trajectory import (
            StationInput,
            minimum_curvature,
            result_to_dict,
            validate_stations,
        )

        if TRAJECTORY_METHOD_ID not in APPROVED_CALCULATION_METHODS:
            raise ValidationError(
                "calculation method is not approved for execution from any entry point",
                method_id=TRAJECTORY_METHOD_ID,
                approved=sorted(APPROVED_CALCULATION_METHODS),
            )
        well_key = str(well_id or "").strip()
        if not well_key:
            raise ValidationError("trajectory execution requires a well id")
        try:
            parsed = [
                StationInput(
                    md=float(item["md"]),
                    inclination_deg=float(item["inclination_deg"]),
                    azimuth_deg=float(item["azimuth_deg"]),
                    md_unit=str(item.get("md_unit") or "m"),
                    source_reference=str(item.get("source_reference") or ""),
                )
                for item in stations
            ]
        except (KeyError, TypeError, ValueError) as error:
            raise ValidationError(
                "trajectory station inputs need numeric MD, inclination and azimuth",
                hint="correct the station row and explicitly select its measured-depth unit",
            ) from error
        issues = validate_stations(parsed)
        if issues:
            raise ValidationError("survey stations failed validation", issues=issues)

        with self._session(session) as active:
            if active.get(Well, well_key) is None:
                raise ValidationError("no such well for trajectory calculation", well_id=well_key)
            run_key = str(survey_run_id or "").strip()
            run = active.get(SurveyRun, run_key) if run_key else None
            if run_key and (run is None or str(run.well_id) != well_key):
                raise ValidationError(
                    "survey run does not belong to the selected well", survey_run_id=run_key
                )

            source_rows: dict[str, SurveyStation] = {}
            source_warning: list[str] = []
            document_id = ""
            version_id = ""
            source_sha256 = ""
            declared_station_ids = [
                str(item.get("station_id") or "").strip()
                for item in stations
                if str(item.get("station_id") or "").strip()
            ]
            declared_run_ids = {
                str(item.get("survey_run_id") or "").strip()
                for item in stations
                if str(item.get("survey_run_id") or "").strip()
            }
            if not run_key and (declared_station_ids or declared_run_ids):
                raise ValidationError(
                    "source SurveyRun station references require selecting their exact SurveyRun",
                    station_ids=declared_station_ids,
                    survey_run_ids=sorted(declared_run_ids),
                )
            if run_key and declared_run_ids - {run_key}:
                raise ValidationError(
                    "station provenance names a different SurveyRun than the selected run",
                    survey_run_id=run_key,
                    supplied_run_ids=sorted(declared_run_ids),
                )
            if run is not None:
                station_ids = declared_station_ids
                if not station_ids:
                    raise ValidationError(
                        "a calculation from a SurveyRun must include at least one member station row id",
                        survey_run_id=run_key,
                    )
                if len(station_ids) != len(set(station_ids)):
                    raise ValidationError(
                        "a SurveyRun station may appear only once", survey_run_id=run_key
                    )
                source_rows = {
                    row.id: row
                    for row in active.scalars(
                        select(SurveyStation).where(
                            SurveyStation.survey_run_id == run_key,
                            SurveyStation.well_id == well_key,
                            SurveyStation.id.in_(station_ids),
                        )
                    )
                }
                if set(source_rows) != set(station_ids):
                    raise ValidationError(
                        "one or more calculation station ids are not members of the selected SurveyRun",
                        survey_run_id=run_key,
                        supplied=station_ids,
                        found=sorted(source_rows),
                    )
                manual_station_count = len(parsed) - len(source_rows)
                if manual_station_count > 0:
                    source_warning.append(
                        f"calculation includes {manual_station_count} station(s) not attached to the selected SurveyRun"
                    )
                if not bool(run.is_current):
                    source_warning.append(
                        "selected SurveyRun is not current; calculation retains that exact revision"
                    )
                if str(run.status or "").upper() != "CONFIRMED":
                    source_warning.append(
                        f"selected SurveyRun review status is {run.status}; calculation is not source-qualified"
                    )
                if int(run.station_count or 0) != len(source_rows):
                    source_warning.append(
                        f"SurveyRun declares {run.station_count} stations but {len(source_rows)} were selected"
                    )
                version_id = str(run.document_version_id or "").strip()
                document_id = str(run.document_id or "").strip()
                if version_id:
                    version = active.get(DocumentVersion, version_id)
                    if version is None:
                        raise ValidationError(
                            "survey run cites a missing source document version",
                            survey_run_id=run_key,
                            document_version_id=version_id,
                        )
                    document_id = document_id or str(version.document_id or "")
                    if str(version.document_id or "") != document_id:
                        raise ValidationError(
                            "survey run source document/version linkage is inconsistent"
                        )
                    source_sha256 = str(version.sha256 or "")
                    if not _valid_sha256(source_sha256):
                        source_warning.append("source document version has no valid SHA-256")
                    if document_id and active.get(Document, document_id) is None:
                        raise ValidationError(
                            "survey run source document is not registered", document_id=document_id
                        )

            result = minimum_curvature(
                parsed,
                north_reference=north_reference,
                datum=datum,
                vertical_section_azimuth_deg=vertical_section_azimuth_deg,
                tie_in=tie_in,
            )
            source_provenance: list[dict[str, Any]] = []
            station_snapshot: list[dict[str, Any]] = []
            for station_input, item in zip(parsed, stations, strict=True):
                station_id = str(item.get("station_id") or "").strip()
                source_row = source_rows.get(station_id)
                item_source = {
                    "source_reference": station_input.source_reference,
                    "source_sha256": str(item.get("source_sha256") or source_sha256 or ""),
                    "source_row_number": item.get("source_row_number"),
                    "survey_station_id": station_id or None,
                    "survey_run_id": run_key if source_row is not None else None,
                }
                if source_row is not None:
                    source_md_unit = str(source_row.md_unit or "")
                    original_numeric = (
                        source_row.md_value,
                        source_row.inclination_value,
                        source_row.azimuth_value,
                    )
                    input_numeric = (
                        station_input.md,
                        station_input.inclination_deg,
                        station_input.azimuth_deg,
                    )
                    input_differs_from_source = (
                        source_md_unit.strip().lower() != station_input.md_unit.strip().lower()
                        or any(value is None for value in original_numeric)
                        or tuple(float(value) for value in original_numeric if value is not None)
                        != input_numeric
                    )
                    item_source["input_differs_from_source"] = input_differs_from_source
                    if input_differs_from_source:
                        source_warning.append(
                            f"survey station {station_id} was edited or its unit differs from the source row"
                        )
                    item_source["source_original"] = {
                        "md": source_row.md_value,
                        "md_unit": source_row.md_unit,
                        "inclination_deg": source_row.inclination_value,
                        "inclination_unit": source_row.inclination_unit,
                        "azimuth_deg": source_row.azimuth_value,
                        "azimuth_unit": source_row.azimuth_unit,
                        "station_number_text": source_row.station_number_text,
                        "quality": source_row.quality,
                        "confirmation_status": source_row.status,
                        "document_id": source_row.document_id,
                        "document_version_id": source_row.document_version_id,
                        "locator_ref": str((source_row.attributes or {}).get("locator_ref") or ""),
                    }
                    source_provenance.append(
                        {
                            "kind": "survey_station",
                            "survey_run_id": run_key,
                            "survey_station_id": station_id,
                            "document_id": source_row.document_id,
                            "document_version_id": source_row.document_version_id,
                            "source_sha256": source_sha256,
                            "input_differs_from_source": input_differs_from_source,
                            "locator_ref": str(
                                (source_row.attributes or {}).get("locator_ref") or ""
                            ),
                        }
                    )
                elif item.get("source_reference") or item.get("source_sha256"):
                    source_provenance.append({"kind": "survey_input", **item_source})
                station_snapshot.append(
                    {
                        "md": station_input.md,
                        "md_unit": station_input.md_unit,
                        "inclination_deg": station_input.inclination_deg,
                        "azimuth_deg": station_input.azimuth_deg,
                        **item_source,
                    }
                )
            provenance = [
                {
                    "kind": "trajectory_calculation",
                    "survey_run_id": run_key or None,
                    "document_id": document_id or None,
                    "document_version_id": version_id or None,
                    "source_sha256": source_sha256 or None,
                    "station_count": len(parsed),
                    "coordinate_mode": result.coordinate_mode,
                },
                *source_provenance,
            ]
            if result.tie_in is not None:
                provenance.append(
                    {
                        "kind": "declared_trajectory_tie_in",
                        **vars(result.tie_in),
                        "source_verified": False,
                    }
                )
                source_warning.append(
                    "absolute tie-in values were declared for this calculation and were not source-verified"
                )
            tie_snapshot = vars(result.tie_in) if result.tie_in is not None else None
            row, created = EngineeringRepository(active).record_calculation(
                method_id=result.method_id,
                method_version=result.method_version,
                calculation_type="directional_trajectory",
                record_state=RecordState.ACTUAL,
                well_id=well_key,
                inputs={
                    "survey_run_id": run_key or None,
                    "stations": station_snapshot,
                    "north_reference": result.north_reference,
                    "datum": result.datum,
                    "vertical_section_azimuth_deg": result.vertical_section_azimuth_deg,
                    "coordinate_mode": result.coordinate_mode,
                    "coordinate_reference": result.coordinate_reference,
                    "tie_in": tie_snapshot,
                },
                outputs=result_to_dict(result),
                assumptions=list(result.assumptions),
                validation={
                    "method": "minimum-curvature",
                    "station_count": len(parsed),
                    "coordinate_mode": result.coordinate_mode,
                    "source_run_confirmed": bool(run and str(run.status).upper() == "CONFIRMED"),
                    "source_run_current": bool(run and run.is_current),
                    "source_warnings": source_warning,
                    "warnings": [*list(result.warnings), *source_warning],
                    "qualification_status": "NOT_QUALIFIED",
                },
                provenance=provenance,
                status=CalculationStatus.COMPUTED,
                origin=KnowledgeOrigin.DERIVED.value
                if source_provenance
                else KnowledgeOrigin.MANUAL.value,
                document_id=document_id,
                document_version_id=version_id,
                triggered_by="engineering.trajectory",
                supersedes_id=supersedes_id or None,
                created_by=created_by,
            )
            return row, created

    def record_mud_bingham_rheology(
        self,
        *,
        well_id: str,
        theta_600: float,
        theta_300: float,
        source_reference_600: str,
        source_reference_300: str,
        section_id: str = "",
        sample_id: str = "",
        viscometer_model: str = "",
        temperature_value: float | None = None,
        temperature_unit: str = "",
        locator_600: Mapping[str, Any] | None = None,
        locator_300: Mapping[str, Any] | None = None,
        created_by: str,
        supersedes_id: str = "",
        session: Session | None = None,
    ) -> tuple[Calculation, bool]:
        """Calculate and persist one source-cited, actual Bingham PV/YP result.

        This is an executable two-point rheology method, deliberately recorded as
        ``NOT_QUALIFIED``. It does not infer source readings or claim to validate model fit.
        """
        from .mud_rheology import bingham_from_600_300

        actor = str(created_by or "").strip()
        if not actor:
            raise ValidationError(
                "mud rheology calculation requires declared recorder attribution; this is not authentication"
            )
        well_key = str(well_id or "").strip()
        reference_600 = str(source_reference_600 or "").strip()
        reference_300 = str(source_reference_300 or "").strip()
        if not well_key:
            raise ValidationError("mud rheology calculation requires a well id")
        if not reference_600 or not reference_300:
            raise ValidationError(
                "both viscometer readings require source references",
                required=["source_reference_600", "source_reference_300"],
            )
        if len(reference_600) > 300 or len(reference_300) > 300:
            raise ValidationError("mud rheology source references must be at most 300 characters")
        model_name = str(viscometer_model or "").strip()
        if not model_name:
            raise ValidationError("declare the viscometer model or source description")
        if len(model_name) > 120:
            raise ValidationError("viscometer model description must be at most 120 characters")
        section_key = str(section_id or "").strip()
        temperature_snapshot: dict[str, Any] | None = None
        if temperature_value is not None or temperature_unit:
            if temperature_value is None or str(temperature_unit).strip() not in {"degC", "degF"}:
                raise ValidationError(
                    "measurement temperature requires a numeric value and explicit degC or degF unit"
                )
            try:
                temperature_number = float(temperature_value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValidationError("measurement temperature must be finite") from exc
            if not math.isfinite(temperature_number):
                raise ValidationError("measurement temperature must be finite")
            temperature_snapshot = {
                "value": temperature_number,
                "unit": str(temperature_unit).strip(),
                "used_in_calculation": False,
            }
        result = bingham_from_600_300(theta_600, theta_300)

        def locator_snapshot(value: Mapping[str, Any] | None, label: str) -> dict[str, Any] | None:
            if value is None:
                return None
            if not isinstance(value, Mapping) or not value:
                raise ValidationError(f"{label} source locator must be a non-empty JSON object")
            try:
                encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
                return json.loads(encoded)
            except (TypeError, ValueError) as exc:
                raise ValidationError(
                    f"{label} source locator must contain finite JSON values"
                ) from exc

        locator_600_snapshot = locator_snapshot(locator_600, "600 rpm")
        locator_300_snapshot = locator_snapshot(locator_300, "300 rpm")
        provenance = [
            {
                "kind": "mud_viscometer_measurement",
                "rpm": 600,
                "source_reference": reference_600,
                "locator": locator_600_snapshot,
                "source_verified": False,
            },
            {
                "kind": "mud_viscometer_measurement",
                "rpm": 300,
                "source_reference": reference_300,
                "locator": locator_300_snapshot,
                "source_verified": False,
            },
        ]
        with self._session(session) as active:
            if active.get(Well, well_key) is None:
                raise ValidationError("no such well for mud rheology calculation", well_id=well_key)
            if section_key:
                section = active.get(WellSection, section_key)
                if section is None or str(section.well_id) != well_key:
                    raise ValidationError(
                        "the selected hole section does not belong to the selected well",
                        well_id=well_key,
                        section_id=section_key,
                    )
            input_snapshot = {
                "theta_600_rpm": {
                    "value": result.theta_600,
                    "unit": "lb/100ft2 dial unit",
                    "dimension": "RHEOLOGY_DIAL_STRESS",
                    "source_kind": "manual_measurement",
                    "provenance": provenance[0],
                },
                "theta_300_rpm": {
                    "value": result.theta_300,
                    "unit": "lb/100ft2 dial unit",
                    "dimension": "RHEOLOGY_DIAL_STRESS",
                    "source_kind": "manual_measurement",
                    "provenance": provenance[1],
                },
            }
            row, created = EngineeringRepository(active).record_calculation(
                method_id=result.method_id,
                method_version=result.method_version,
                calculation_type="mud_rheology_bingham",
                record_state=RecordState.ACTUAL,
                well_id=well_key,
                section_id=section_key,
                inputs={
                    **input_snapshot,
                    "viscometer_model": {
                        "value": model_name,
                        "unit": "declared description",
                        "source_kind": "user_declaration",
                    },
                    "sample_id": {
                        "value": str(sample_id or "").strip() or None,
                        "unit": "identifier",
                        "source_kind": "user_declaration",
                    },
                    "measurement_temperature": temperature_snapshot,
                },
                outputs={
                    "plastic_viscosity": {
                        "value": result.plastic_viscosity_cp,
                        "unit": "cP",
                        "basis": "theta_600_rpm - theta_300_rpm",
                    },
                    "yield_point": {
                        "value": result.yield_point_lb_per_100ft2,
                        "unit": "lb/100ft2",
                        "basis": "theta_300_rpm - plastic_viscosity",
                    },
                    "model": result.model,
                },
                assumptions=list(result.assumptions),
                validation={
                    "execution_status": "EXECUTED",
                    "input_validation_status": "PASS",
                    "qualification_status": result.qualification_status,
                    "approval_status": "NOT_REQUESTED",
                    "field_use_authorization": "NOT_AUTHORIZED",
                    "method_id": result.method_id,
                    "method_version": result.method_version,
                    "reference_basis": "Conventional 600/300 rpm Bingham PV/YP arithmetic; no controlled standard revision is registered or verified in this product.",
                    "warnings": list(result.warnings),
                    "model_fit_assessed": False,
                    "source_measurements_independently_verified": False,
                },
                provenance=provenance,
                origin=KnowledgeOrigin.DERIVED.value,
                status=CalculationStatus.COMPUTED,
                triggered_by="engineering.mud_rheology",
                supersedes_id=supersedes_id or None,
                created_by=actor,
                attributes={
                    "engineering_scope": "mud_rheology_two_point_calculation_only",
                    "execution_status": "EXECUTED",
                    "input_validation_status": "PASS",
                    "qualification_status": result.qualification_status,
                    "approval_status": "NOT_REQUESTED",
                    "field_use_authorization": "NOT_AUTHORIZED",
                },
            )
            return row, created

    def record_npt_rollup(
        self,
        *,
        well_id: str,
        supersedes_id: str = "",
        created_by: str = "system",
        session: Session | None = None,
    ) -> tuple[Calculation, bool]:
        """Sum a well's promoted NPT hours into a stored, cited engineering record.

        Returns the calculation and whether it was created, so a caller that runs this twice can tell a
        fresh result from the stored one it just matched.

        The inputs are the NPT rows themselves - one ``calculation_input`` each, carrying that row's own
        ``document_version_id`` - which is what makes the dependency edge auditable per source rather than
        per total: one revised report among five marks one input stale, and the report says which.

        ``supersedes_id`` is never filled in automatically.  A newer result supersedes an older one when a
        person says it does; this service does not decide that a stored number is obsolete.
        """
        identifier = str(well_id or "").strip()
        if not identifier:
            raise ValidationError(
                "a lost-time roll-up has to name the well it is about",
                hint="pass well_id=<the well whose NPT rows to sum>",
            )
        # The unit is the column's meaning, but the registry still has to recognise it: an unresolvable
        # unit would put a dimensionless number in a table whose whole purpose is comparability.
        try:
            unit = resolve_unit(NPT_ROLLUP_UNIT)
        except (UnitError, ValueError, KeyError) as error:  # pragma: no cover - registry regression
            raise ValidationError(
                f"the unit registry does not recognise {NPT_ROLLUP_UNIT!r}",
                hint="a lost-time total has to carry a unit the platform can compare",
            ) from error
        if unit.dimension.value != "TIME":
            raise ValidationError(
                f"{NPT_ROLLUP_UNIT!r} resolves to {unit.dimension.value}, not TIME",
                hint="a duration total must be a time; refusing to store it under another dimension",
            )

        with self._session(session) as active:
            well = active.get(Well, identifier)
            if well is None:
                raise ValidationError(
                    "no such well, so there is nothing to roll up",
                    hint="the subject of an engineering record has to resolve to a row",
                    well_id=identifier,
                )
            records = OperationsRepository(active).list_npt(
                well_id=identifier, limit=_MAX_RECORDS + 1
            )
            if len(records) > _MAX_RECORDS:
                raise ValidationError(
                    "too many NPT rows to roll up in one record",
                    hint=(
                        "a truncated read would store a total that is quietly too small; narrow the"
                        " scope or raise the ceiling deliberately"
                    ),
                    well_id=identifier,
                    limit=_MAX_RECORDS,
                )

            subject = SubjectKey(
                well_id=identifier,
                property_name=normalize_property(NPT_ROLLUP_PROPERTY),
                record_state=normalize_state(RecordState.ACTUAL.value),
            ).render()

            inputs: dict[str, Any] = {}
            citations: dict[str, dict[str, Any]] = {}
            total = 0.0
            quantified = 0
            without_duration = 0
            without_evidence = 0
            for record in records:
                record_id = str(getattr(record, "id", "") or "").strip()
                row_well_id = str(getattr(record, "well_id", "") or "").strip()
                if not record_id:
                    raise ValidationError(
                        "an NPT input has no durable record id",
                        hint="promote the source row again before rolling it up",
                        well_id=identifier,
                    )
                if row_well_id and row_well_id != identifier:
                    raise ValidationError(
                        "an NPT input belongs to a different well",
                        hint="a roll-up may only consume rows from its named well",
                        well_id=identifier,
                        npt_record_id=record_id,
                        input_well_id=row_well_id,
                    )
                status = str(
                    getattr(getattr(record, "status", ""), "value", getattr(record, "status", ""))
                    or ""
                )
                if status.strip().upper() in {"REJECTED", "SUPERSEDED", "RETIRED"}:
                    raise ValidationError(
                        "a rejected or superseded NPT row cannot be an executable input",
                        hint="remove the rejected row from the authoritative scope or promote its replacement",
                        well_id=identifier,
                        npt_record_id=record_id,
                        status=status,
                    )
                record_state = (
                    str(
                        getattr(
                            getattr(record, "record_state", ""),
                            "value",
                            getattr(record, "record_state", ""),
                        )
                        or ""
                    )
                    .strip()
                    .upper()
                )
                if record_state and record_state != RecordState.ACTUAL.value:
                    raise ValidationError(
                        "an NPT input is not an ACTUAL record",
                        hint="the NPT roll-up only accepts actual promoted source rows",
                        well_id=identifier,
                        npt_record_id=record_id,
                        record_state=record_state,
                    )

                hours = getattr(record, "duration_hours", None)
                if hours is None:
                    # Counted, never imputed: "nothing was recorded" is not "nothing was lost".
                    without_duration += 1
                    continue
                if isinstance(hours, bool):
                    raise ValidationError(
                        "an NPT row states a malformed duration",
                        hint="duration_hours must be a finite non-negative number, not a boolean",
                        well_id=identifier,
                        npt_record_id=record_id,
                        duration_hours=repr(hours),
                    )
                try:
                    value = float(hours)
                except (TypeError, ValueError, OverflowError) as error:
                    raise ValidationError(
                        "an NPT row states a malformed duration",
                        hint="duration_hours must be a finite non-negative number",
                        well_id=identifier,
                        npt_record_id=record_id,
                        duration_hours=repr(hours),
                    ) from error
                if not math.isfinite(value):
                    # A NaN or an infinity would poison the total silently - every comparison against it
                    # is false, so the stored number would look like a number and behave like nothing.
                    raise ValidationError(
                        "an NPT row states a duration that is not a finite number",
                        hint="fix the promoted row; a total cannot be computed from it",
                        well_id=identifier,
                        npt_record_id=record_id,
                        duration_hours=repr(hours),
                    )
                if value < 0.0:
                    raise ValidationError(
                        "an NPT row states a negative duration",
                        hint="NPT duration_hours cannot be negative",
                        well_id=identifier,
                        npt_record_id=record_id,
                        duration_hours=value,
                    )

                evidence = _evidence_of(record)
                row_version_id = str(getattr(record, "document_version_id", "") or "")
                evidence_version_id = str(evidence.get("document_version_id") or "")
                if row_version_id and evidence_version_id and row_version_id != evidence_version_id:
                    raise ValidationError(
                        "an NPT input cites conflicting document versions",
                        hint="the row and its provenance must name the same source version",
                        well_id=identifier,
                        npt_record_id=record_id,
                        row_document_version_id=row_version_id,
                        evidence_document_version_id=evidence_version_id,
                    )
                version_id = row_version_id or evidence_version_id
                if not version_id:
                    without_evidence += 1
                    raise ValidationError(
                        "every summed NPT row must cite a document version",
                        hint="re-promote the source row so its evidence and source digest are present",
                        well_id=identifier,
                        npt_record_id=record_id,
                    )
                version = active.get(DocumentVersion, version_id)
                if version is None:
                    raise ValidationError(
                        "an NPT input cites a document version that does not exist",
                        hint="repair the promoted source row before executing a calculation",
                        well_id=identifier,
                        npt_record_id=record_id,
                        document_version_id=version_id,
                    )
                if not bool(version.is_current):
                    raise ValidationError(
                        "an NPT input cites a superseded document version",
                        hint="the stored historical calculation remains readable; promote the current source before re-running",
                        well_id=identifier,
                        npt_record_id=record_id,
                        document_version_id=version_id,
                    )
                if active.get(Document, str(version.document_id)) is None:
                    raise ValidationError(
                        "an NPT input cites a document version without its document",
                        hint="repair the source registry before executing a calculation",
                        well_id=identifier,
                        npt_record_id=record_id,
                        document_version_id=version_id,
                    )
                if not _valid_sha256(str(version.sha256 or "")):
                    raise ValidationError(
                        "an NPT input cites a document version with a malformed digest",
                        hint="re-ingest the source so its content digest is recorded",
                        well_id=identifier,
                        npt_record_id=record_id,
                        document_version_id=version_id,
                    )
                evidence["document_version_id"] = version_id
                row_document_id = str(getattr(record, "document_id", "") or "")
                evidence_document_id = str(evidence.get("document_id") or "")
                version_document_id = str(version.document_id or "")
                if row_document_id and row_document_id != version_document_id:
                    raise ValidationError(
                        "an NPT input names a document that does not own its version",
                        hint="repair the promoted evidence chain before executing a calculation",
                        well_id=identifier,
                        npt_record_id=record_id,
                        document_id=row_document_id,
                        document_version_id=version_id,
                    )
                if evidence_document_id and evidence_document_id != version_document_id:
                    raise ValidationError(
                        "an NPT input provenance names a document that does not own its version",
                        hint="repair the promoted evidence chain before executing a calculation",
                        well_id=identifier,
                        npt_record_id=record_id,
                        document_id=evidence_document_id,
                        document_version_id=version_id,
                    )
                evidence["document_id"] = (
                    row_document_id or evidence_document_id or version_document_id
                )
                source_digest = str(evidence.get("source_sha256") or "")
                if not _valid_sha256(source_digest) or source_digest != str(version.sha256 or ""):
                    raise ValidationError(
                        "an NPT input does not carry the digest of its cited source version",
                        hint="re-promote the source row; an executable result needs verified evidence",
                        well_id=identifier,
                        npt_record_id=record_id,
                        document_version_id=version_id,
                    )

                input_name = _input_name(record)
                if input_name in inputs:
                    raise ValidationError(
                        "two NPT inputs would have the same indexed name",
                        hint="source row identities must be unique before a calculation can be stored",
                        well_id=identifier,
                        npt_record_id=record_id,
                        input_name=input_name,
                    )
                total += value
                if not math.isfinite(total):
                    raise ValidationError(
                        "the NPT total is not a finite number",
                        hint="the source durations overflow the supported numeric range",
                        well_id=identifier,
                    )
                quantified += 1
                inputs[input_name] = {
                    "value": value,
                    "unit": NPT_ROLLUP_UNIT,
                    "dimension": unit.dimension.value,
                    "subject_key": subject,
                    "source_kind": "npt_record",
                    "provenance": evidence,
                }
                if version_id not in citations:
                    citations[version_id] = {
                        key: value
                        for key, value in evidence.items()
                        if key in ("document_id", "document_version_id", "source_sha256")
                    }

            if quantified == 0:
                raise ValidationError(
                    "this well has no NPT row that states a duration, so there is no total to record",
                    hint=(
                        "promote the reports that state lost time first; a roll-up of nothing is not"
                        " zero hours"
                    ),
                    well_id=identifier,
                    records=len(records),
                )
            if not citations:
                raise ValidationError(
                    "none of this well's NPT rows cite a document version",
                    hint=(
                        "a derived engineering record has to cite its evidence; these rows were not"
                        " promoted from a document"
                    ),
                    well_id=identifier,
                    records=quantified,
                )

            return EngineeringRepository(active).record_calculation(
                method_id=NPT_ROLLUP_METHOD_ID,
                method_version=NPT_ROLLUP_METHOD_VERSION,
                calculation_type=NPT_ROLLUP_PROPERTY,
                record_state=RecordState.ACTUAL,
                well_id=identifier,
                inputs=inputs,
                outputs={
                    NPT_ROLLUP_PROPERTY: {
                        # Four decimals is the rounding ``npt_totals`` and ``_npt_hours_by_section``
                        # already use for this quantity, so the three agree on the same number.
                        "value": round(total, 4),
                        "unit": NPT_ROLLUP_UNIT,
                        "dimension": unit.dimension.value,
                    },
                    "records": quantified,
                },
                validation={
                    "records_considered": len(records),
                    "records_summed": quantified,
                    # Reported rather than silently dropped: the total is only as complete as this says.
                    "records_without_duration": without_duration,
                    "records_without_evidence": without_evidence,
                },
                status=CalculationStatus.COMPUTED,
                # No single ``document_version_id`` on the row: several versions contribute, and naming
                # one of them would misattribute the rest.  The citations live per input, where the
                # change-impact query reads them.
                provenance=[citations[key] for key in sorted(citations)],
                origin=_ORIGIN,
                triggered_by=_TRIGGERED_BY,
                supersedes_id=supersedes_id,
                created_by=created_by,
            )

    def npt_rollup_subject(self, well_id: str) -> str:
        """The canonical subject key a roll-up for this well is filed under.

        Exposed because a caller asking "what depends on this well's lost time" needs the exact key the
        writer used, and re-deriving it by hand is how two spellings of one subject appear.
        """
        identifier = str(well_id or "").strip()
        if not identifier:
            raise ValidationError("a subject key needs the well it is about", hint="pass well_id")
        return SubjectKey(
            well_id=identifier,
            property_name=normalize_property(NPT_ROLLUP_PROPERTY),
            record_state=normalize_state(RecordState.ACTUAL.value),
        ).render()


def _valid_sha256(value: str) -> bool:
    """Accept only the registry's full lowercase/uppercase hexadecimal content digest."""
    return len(value) == 64 and all(character in "0123456789abcdefABCDEF" for character in value)


def _input_name(record: NptRecord) -> str:
    """A stable, collision-resistant name for the input one NPT row contributes.

    ``identity_key`` is preferred because promotion derives it from what the source said and where it said
    it, so re-promoting the same version reuses it and the roll-up's identity does not move.  A row entered
    by hand has none, and its primary key is the only stable handle it has.  A long source identity is
    digested instead of truncated: two different rows must never overwrite one another in the JSON input
    map just because their first 80 characters happen to match.
    """
    handle = str(getattr(record, "identity_key", "") or "").strip() or str(record.id)
    candidate = f"npt.{handle}"
    return candidate if len(candidate) <= 80 else f"npt.k256:{sha256_text(handle)[:64]}"


def _evidence_of(record: NptRecord) -> dict[str, Any]:
    """Copy one NPT row's recorded evidence into its calculation input.

    The calculation keeps the complete selected provenance mapping, not only its ids.  That preserves the
    locator, excerpt and source path needed for human navigation while the durable document/version ids and
    digest remain the fields the execution validator checks.  The mapping is a snapshot of the promoted row;
    it is not a second evidence system and it never attempts to re-read or reinterpret the source.
    """
    stored = getattr(record, "provenance", None)
    entries: list[Mapping[str, Any]] = []
    if isinstance(stored, Sequence) and not isinstance(stored, str | bytes):
        entries.extend(item for item in stored if isinstance(item, Mapping))
    elif isinstance(stored, Mapping):
        entries.append(stored)

    record_version_id = str(getattr(record, "document_version_id", "") or "")
    selected: Mapping[str, Any] | None = None
    if record_version_id:
        selected = next(
            (
                item
                for item in entries
                if str(item.get("document_version_id") or "") == record_version_id
            ),
            None,
        )
    if selected is None and entries:
        selected = entries[0]

    citation: dict[str, Any] = dict(selected or {})
    for column in ("document_id", "document_version_id"):
        value = str(getattr(record, column, "") or "")
        if value and not citation.get(column):
            citation[column] = value
    citation["npt_record_id"] = str(getattr(record, "id", "") or "")
    handle = str(getattr(record, "identity_key", "") or "").strip()
    if handle:
        citation["npt_identity_key"] = handle
    return citation
