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
- Dogleg severity is reported as degrees(beta) / dMD in the declared MD unit, plus the
  conventional per-30 m and per-100 ft values computed with the exact factors 30 and 100.
- Vertical section is projected along a caller-selected vertical-section azimuth; when
  none is selected the overall closure azimuth of the last station is used and recorded
  as an explicit assumption, never silently.

Limits: minimum curvature is a geometric interpolation between stations; it is NOT a
survey-uncertainty model (no ISCWSA error model is implemented or claimed), and it says
nothing about anti-collision. Those remain on the roadmap.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ..core.errors import ValidationError

TRAJECTORY_METHOD_ID = "survey.minimum_curvature"
TRAJECTORY_METHOD_VERSION = "1"

#: MD units this method accepts. Anything else is refused, never guessed.
SUPPORTED_MD_UNITS = frozenset({"m", "ft"})
#: Exact conversion factors used only when a secondary output unit is requested.
FT_PER_M = 3.280839895


@dataclass(frozen=True)
class StationInput:
    """One survey station as entered/imported - values exactly as the source stated them."""

    md: float
    inclination_deg: float
    azimuth_deg: float
    md_unit: str = "m"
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


@dataclass(frozen=True)
class TrajectoryResult:
    method_id: str
    method_version: str
    md_unit: str
    north_reference: str
    datum: str
    vertical_section_azimuth_deg: float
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
        if st.md_unit != unit:
            issues.append(f"station {i}: MD unit {st.md_unit!r} differs from station 0 {unit!r}")
        if not 0.0 <= st.inclination_deg <= 180.0:
            issues.append(f"station {i}: inclination {st.inclination_deg} outside [0, 180] deg")
        if not 0.0 <= st.azimuth_deg < 360.0:
            issues.append(f"station {i}: azimuth {st.azimuth_deg} outside [0, 360) deg")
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
    warnings: list[str] = []

    results: list[StationResult] = []
    tvd = north = east = 0.0
    # first station defines the origin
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
        cos_beta = math.cos(i1) * math.cos(i2) + math.sin(i1) * math.sin(i2) * math.cos(a2 - a1)
        cos_beta = min(1.0, max(-1.0, cos_beta))
        beta = math.acos(cos_beta)
        dmd = cur.md - prev.md
        if dmd <= 0:  # already covered by validation; keep as a hard guard
            raise ValidationError("non-increasing MD reached the calculator")
        rf = 1.0 if beta < 1e-12 else (2.0 / beta) * math.tan(beta / 2.0)
        dtvd = (dmd / 2.0) * (math.cos(i1) + math.cos(i2)) * rf
        dn = (dmd / 2.0) * (math.sin(i1) * math.cos(a1) + math.sin(i2) * math.cos(a2)) * rf
        de = (dmd / 2.0) * (math.sin(i1) * math.sin(a1) + math.sin(i2) * math.sin(a2)) * rf
        tvd += dtvd
        north += dn
        east += de
        closure = math.hypot(north, east)
        closure_az = math.degrees(math.atan2(east, north)) % 360.0
        dls = math.degrees(beta) / dmd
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
                dogleg_severity_per_30m=dls * 30.0,
                dogleg_severity_per_100ft=dls * 100.0,
                course_length=dmd,
                vertical_section=0.0,  # filled below once VS azimuth is known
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
                "vertical_section": r.northing * math.cos(vs_rad) + r.easting * math.sin(vs_rad),
            }
        )
        for r in results
    ]
    assumptions = (
        f"north reference declared by caller: {north_reference or 'unspecified'}",
        f"datum declared by caller: {datum or 'unspecified'}",
        vs_assumption,
        "minimum-curvature geometric interpolation only; no survey-uncertainty (ISCWSA) model",
        "no anti-collision/separation-factor computation",
    )
    last = results[-1]
    return TrajectoryResult(
        method_id=TRAJECTORY_METHOD_ID,
        method_version=TRAJECTORY_METHOD_VERSION,
        md_unit=md_unit,
        north_reference=north_reference or "unspecified",
        datum=datum or "unspecified",
        vertical_section_azimuth_deg=vs_az,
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
        "total_md": result.total_md,
        "final_tvd": result.final_tvd,
        "final_northing": result.final_northing,
        "final_easting": result.final_easting,
        "assumptions": list(result.assumptions),
        "warnings": list(result.warnings),
        "stations": [vars(r) for r in result.stations],
    }
