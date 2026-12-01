"""Directional survey trajectory calculation - minimum-curvature method, version 1.

Method basis: the industry-standard minimum-curvature (radius-of-curvature) method for
interpolating between survey stations. Conventions, declared explicitly:

- Measured depth (MD) is strictly increasing along the well; the unit is declared by the
  caller (``m`` or ``ft``) and results are reported in that same unit - the platform never
  silently converts incompatible units, it only applies the declared, exact factor when a
  secondary unit is requested.
- Inclination is in degrees from vertical, valid range [0, 180]. Azimuth is in degrees
  clockwise from the selected north reference, valid range [0, 360). The north reference
  (grid/true/magnetic) and datum are caller-declared assumptions; this module computes
  geometry only and never claims which north is correct.
- Between stations i and i+1 with dogleg angle beta (radians):

      RF  = (2 / beta) * tan(beta / 2)          (RF = 1 when beta -> 0)
      dMD = MD[i+1] - MD[i]
      dTVD = (dMD / 2) * (cos I_i + cos I_i+1) * RF
      dN   = (dMD / 2) * (sin I_i * cos A_i + sin I_i+1 * cos A_i+1) * RF
      dE   = (dMD / 2) * (sin I_i * sin A_i + sin I_i+1 * sin A_i+1) * RF

  with I/A in radians inside the trigonometric functions.
- Dogleg severity is reported as degrees(beta) / dMD in the declared MD unit. Cross-unit
  normalizations use 30.48 m per 100 ft and 0.3048 m per ft, not rounded nominal factors.
- Vertical section is projected along a caller-selected vertical-section azimuth; when
  none is selected the overall closure azimuth of the last station is used and recorded
  as an explicit assumption, never silently.

Limits: minimum curvature is a geometric interpolation between stations; it is NOT a
survey-uncertainty model (no ISCWSA error model is implemented or claimed), and it says
nothing about anti-collision. Those remain on the roadmap.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..core.errors import ValidationError

TRAJECTORY_METHOD_ID = "survey.minimum_curvature"
TRAJECTORY_METHOD_VERSION = "1"

#: MD units this method accepts. Anything else is refused, never guessed.
SUPPORTED_MD_UNITS = frozenset({"m", "ft"})
#: Exact conversion factors used only when a secondary output unit is requested.
FT_PER_M = 1.0 / 0.3048


@dataclass(frozen=True)
class StationInput:
    """One survey station as entered/imported - values exactly as the source stated them."""

    md: float
    inclination_deg: float
    azimuth_deg: float
    md_unit: str = "m"
    source_reference: str = ""


@dataclass(frozen=True)
class TrajectoryTieIn:
    """Explicit coordinate origin for an absolute trajectory result."""

    tvd: float
    northing: float
    easting: float
    unit: str
    coordinate_reference: str
    source_reference: str = ""


@dataclass(frozen=True)
class StationResult:
    """Computed position of one station (minimum curvature from the previous station)."""

    md: float
    inclination_deg: float
    azimuth_deg: float
    tvd: float
    northing: float
    easting: float
    closure_distance: float
    closure_azimuth_deg: float
    dogleg_severity: float  # deg per md_unit
    dogleg_severity_per_30m: float
    dogleg_severity_per_100ft: float
    course_length: float
    vertical_section: float
    tvd_offset: float = 0.0
    northing_offset: float = 0.0
    easting_offset: float = 0.0


@dataclass(frozen=True)
class TrajectoryResult:
    method_id: str
    method_version: str
    md_unit: str
    north_reference: str
    datum: str
    vertical_section_azimuth_deg: float
    coordinate_mode: str
    coordinate_reference: str
    tie_in: TrajectoryTieIn | None
    stations: tuple[StationResult, ...]
    assumptions: tuple[str, ...]
    warnings: tuple[str, ...]
    total_md: float
    final_tvd: float
    final_northing: float
    final_easting: float


def _finite(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{label} is not a number", got=repr(value)) from None
    if not math.isfinite(result):
        raise ValidationError(f"{label} is not finite", got=repr(value))
    return result


def validate_stations(stations: Sequence[StationInput]) -> list[str]:
    """Return every structural problem found; an empty list means the set is usable."""
    issues: list[str] = []
    if len(stations) < 2:
        issues.append("at least two survey stations are required")
        return issues
    unit = stations[0].md_unit
    if unit not in SUPPORTED_MD_UNITS:
        raise ValidationError("unsupported MD unit", supported=sorted(SUPPORTED_MD_UNITS), got=unit)
    for i, st in enumerate(stations):
        md = _finite(st.md, f"station {i} MD")
        inclination = _finite(st.inclination_deg, f"station {i} inclination")
        azimuth = _finite(st.azimuth_deg, f"station {i} azimuth")
        if md < 0.0:
            issues.append(f"station {i}: MD must be non-negative")
        if st.md_unit != unit:
            issues.append(f"station {i}: MD unit {st.md_unit!r} differs from station 0 {unit!r}")
        if not 0.0 <= inclination <= 180.0:
            issues.append(f"station {i}: inclination {inclination} outside [0, 180] deg")
        if not 0.0 <= azimuth < 360.0:
            issues.append(f"station {i}: azimuth {azimuth} outside [0, 360) deg")
    mds = [_finite(s.md, f"station {i} MD") for i, s in enumerate(stations)]
    for i in range(1, len(mds)):
        if mds[i] == mds[i - 1]:
            issues.append(f"stations {i - 1} and {i}: duplicate MD {mds[i]}")
        elif mds[i] < mds[i - 1]:
            issues.append(f"stations {i - 1} and {i}: MD decreases ({mds[i - 1]} -> {mds[i]})")
    return issues


def minimum_curvature(
    stations: Sequence[StationInput],
    *,
    north_reference: str = "grid",
    datum: str = "",
    vertical_section_azimuth_deg: float | None = None,
    tie_in: TrajectoryTieIn | Mapping[str, Any] | None = None,
) -> TrajectoryResult:
    """Compute the trajectory with the minimum-curvature method.

    Raises ValidationError on invalid input; returns warnings (never silent gaps) for
    conditions like a zero-length course.
    """
    if not stations:
        raise ValidationError("no survey stations supplied")
    issues = validate_stations(stations)
    if issues:
        raise ValidationError("survey stations failed validation", issues=issues)
    md_unit = stations[0].md_unit
    north_ref = str(north_reference or "").strip().lower()
    if north_ref not in {"grid", "true", "magnetic"}:
        raise ValidationError(
            "north_reference must be explicitly grid, true, or magnetic",
            allowed=["grid", "true", "magnetic"],
        )
    datum_name = str(datum or "").strip()
    tie: TrajectoryTieIn | None
    if isinstance(tie_in, Mapping):
        try:
            tie = TrajectoryTieIn(
                tvd=float(tie_in["tvd"]),
                northing=float(tie_in["northing"]),
                easting=float(tie_in["easting"]),
                unit=str(tie_in["unit"]),
                coordinate_reference=str(tie_in["coordinate_reference"]),
                source_reference=str(tie_in.get("source_reference") or ""),
            )
        except (KeyError, TypeError, ValueError) as error:
            raise ValidationError(
                "tie-in needs finite TVD, Northing, Easting, unit and CRS"
            ) from error
    else:
        tie = tie_in
    if tie is not None:
        coordinates = (
            _finite(tie.tvd, "tie-in TVD"),
            _finite(tie.northing, "tie-in Northing"),
            _finite(tie.easting, "tie-in Easting"),
        )
        if tie.unit not in SUPPORTED_MD_UNITS:
            raise ValidationError(
                "unsupported tie-in coordinate unit", supported=sorted(SUPPORTED_MD_UNITS)
            )
        if not str(tie.coordinate_reference or "").strip() or not datum_name or not north_ref:
            raise ValidationError(
                "absolute coordinates require a tie-in CRS, declared datum and north reference"
            )
        factor = 1.0
        if tie.unit != md_unit:
            factor = FT_PER_M if tie.unit == "m" and md_unit == "ft" else 1.0 / FT_PER_M
        tie = TrajectoryTieIn(
            tvd=coordinates[0] * factor,
            northing=coordinates[1] * factor,
            easting=coordinates[2] * factor,
            unit=md_unit,
            coordinate_reference=str(tie.coordinate_reference).strip(),
            source_reference=str(tie.source_reference or ""),
        )
    elif datum_name:
        # A datum declaration alone is descriptive; without an origin the output remains relative.
        pass

    warnings: list[str] = []
    if tie is None:
        warnings.append(
            "coordinates are RELATIVE to the first station; no absolute tie-in was supplied"
        )
    results: list[StationResult] = []
    tvd_offset = north_offset = east_offset = 0.0
    tvd = tie.tvd if tie else 0.0
    north = tie.northing if tie else 0.0
    east = tie.easting if tie else 0.0
    # first station defines the relative origin; explicit tie-in coordinates are added only when supplied.
    first = stations[0]
    results.append(
        StationResult(
            md=first.md,
            inclination_deg=first.inclination_deg,
            azimuth_deg=first.azimuth_deg,
            tvd=tvd,
            northing=north,
            easting=east,
            closure_distance=0.0,
            closure_azimuth_deg=first.azimuth_deg,
            dogleg_severity=0.0,
            dogleg_severity_per_30m=0.0,
            dogleg_severity_per_100ft=0.0,
            course_length=0.0,
            vertical_section=0.0,
        )
    )
    for i in range(1, len(stations)):
        prev, cur = stations[i - 1], stations[i]
        i1, a1 = math.radians(prev.inclination_deg), math.radians(prev.azimuth_deg)
        i2, a2 = math.radians(cur.inclination_deg), math.radians(cur.azimuth_deg)
        v1 = (math.sin(i1) * math.cos(a1), math.sin(i1) * math.sin(a1), math.cos(i1))
        v2 = (math.sin(i2) * math.cos(a2), math.sin(i2) * math.sin(a2), math.cos(i2))
        dot = sum(left * right for left, right in zip(v1, v2, strict=True))
        cross = (
            v1[1] * v2[2] - v1[2] * v2[1],
            v1[2] * v2[0] - v1[0] * v2[2],
            v1[0] * v2[1] - v1[1] * v2[0],
        )
        cross_norm = math.sqrt(sum(component * component for component in cross))
        beta = math.atan2(cross_norm, min(1.0, max(-1.0, dot)))
        if math.pi - beta <= 1e-6:
            raise ValidationError(
                "near-antiparallel survey directions make minimum-curvature interpolation singular",
                station_from=i - 1,
                station_to=i,
                dogleg_deg=math.degrees(beta),
            )
        dmd = cur.md - prev.md
        if dmd <= 0:  # already covered by validation; keep as a hard guard
            raise ValidationError("non-increasing MD reached the calculator")
        if beta < 1e-5:
            beta2 = beta * beta
            rf = 1.0 + beta2 / 12.0 + beta2 * beta2 / 120.0
        else:
            rf = (2.0 / beta) * math.tan(beta / 2.0)
        dtvd = (dmd / 2.0) * (math.cos(i1) + math.cos(i2)) * rf
        dn = (dmd / 2.0) * (math.sin(i1) * math.cos(a1) + math.sin(i2) * math.cos(a2)) * rf
        de = (dmd / 2.0) * (math.sin(i1) * math.sin(a1) + math.sin(i2) * math.sin(a2)) * rf
        tvd_offset += dtvd
        north_offset += dn
        east_offset += de
        tvd += dtvd
        north += dn
        east += de
        closure = math.hypot(north_offset, east_offset)
        closure_az = math.degrees(math.atan2(east_offset, north_offset)) % 360.0
        dls = math.degrees(beta) / dmd
        factor_30m = 30.0 if md_unit == "m" else 30.0 / 0.3048
        factor_100ft = 30.48 if md_unit == "m" else 100.0
        if beta < 1e-12:
            warnings.append(f"stations {i - 1}->{i}: zero dogleg (straight course)")
        results.append(
            StationResult(
                md=cur.md,
                inclination_deg=cur.inclination_deg,
                azimuth_deg=cur.azimuth_deg,
                tvd=tvd,
                northing=north,
                easting=east,
                closure_distance=closure,
                closure_azimuth_deg=closure_az,
                dogleg_severity=dls,
                dogleg_severity_per_30m=dls * factor_30m,
                dogleg_severity_per_100ft=dls * factor_100ft,
                course_length=dmd,
                vertical_section=0.0,  # filled below once VS azimuth is known
                tvd_offset=tvd_offset,
                northing_offset=north_offset,
                easting_offset=east_offset,
            )
        )
    # vertical section needs a VS azimuth; default to the final closure azimuth, recorded
    if vertical_section_azimuth_deg is None:
        vs_az = results[-1].closure_azimuth_deg
        vs_assumption = (
            "no vertical-section azimuth selected; the final station's closure azimuth "
            f"({vs_az:.4f} deg) was used and is recorded here"
        )
    else:
        if not 0.0 <= vertical_section_azimuth_deg < 360.0:
            raise ValidationError(
                "vertical-section azimuth outside [0, 360) deg", got=vertical_section_azimuth_deg
            )
        vs_az = vertical_section_azimuth_deg
        vs_assumption = f"vertical-section azimuth explicitly selected: {vs_az:.4f} deg"
    vs_rad = math.radians(vs_az)
    results = [
        StationResult(
            **{
                **r.__dict__,
                "vertical_section": r.northing_offset * math.cos(vs_rad)
                + r.easting_offset * math.sin(vs_rad),
            }
        )
        for r in results
    ]
    assumptions = (
        f"north reference declared by caller: {north_ref}",
        f"datum declared by caller: {datum_name or 'unspecified'}",
        (
            f"absolute coordinates use explicit tie-in and CRS {tie.coordinate_reference}"
            if tie
            else "relative coordinates only; first survey station is the local origin"
        ),
        vs_assumption,
        "minimum-curvature geometric interpolation only; no survey-uncertainty (ISCWSA) model",
        "no anti-collision/separation-factor computation",
    )
    last = results[-1]
    return TrajectoryResult(
        method_id=TRAJECTORY_METHOD_ID,
        method_version=TRAJECTORY_METHOD_VERSION,
        md_unit=md_unit,
        north_reference=north_ref,
        datum=datum_name or "unspecified",
        vertical_section_azimuth_deg=vs_az,
        coordinate_mode="ABSOLUTE" if tie else "RELATIVE",
        coordinate_reference=tie.coordinate_reference if tie else "LOCAL_ORIGIN",
        tie_in=tie,
        stations=tuple(results),
        assumptions=tuple(assumptions),
        warnings=tuple(warnings),
        total_md=last.md,
        final_tvd=last.tvd,
        final_northing=last.northing,
        final_easting=last.easting,
    )


def result_to_dict(result: TrajectoryResult) -> dict[str, Any]:
    """JSON-safe serialization used for the persisted calculation record."""
    return {
        "method_id": result.method_id,
        "method_version": result.method_version,
        "md_unit": result.md_unit,
        "north_reference": result.north_reference,
        "datum": result.datum,
        "vertical_section_azimuth_deg": result.vertical_section_azimuth_deg,
        "coordinate_mode": result.coordinate_mode,
        "coordinate_reference": result.coordinate_reference,
        "tie_in": vars(result.tie_in) if result.tie_in is not None else None,
        "qualification_status": "NOT_QUALIFIED",
        "total_md": result.total_md,
        "final_tvd": result.final_tvd,
        "final_northing": result.final_northing,
        "final_easting": result.final_easting,
        "assumptions": list(result.assumptions),
        "warnings": list(result.warnings),
        "stations": [vars(r) for r in result.stations],
    }
