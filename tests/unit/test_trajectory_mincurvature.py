"""Quality gates for survey.minimum_curvature V1 (Phase 5/18).

Method reference: industry-standard minimum-curvature interpolation between survey
stations (see engineering/trajectory.py docstring for the declared formulas and limits).

Evidence here: closed-form cases (vertical, constant-inclination), an independent
vector-based check, unit handling, boundary cases, invalid-input refusal, and the
persisted calculation record (input snapshot + reproducibility).
"""

from __future__ import annotations

import math

import pytest

from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.engineering.trajectory import (
    TRAJECTORY_METHOD_ID,
    TRAJECTORY_METHOD_VERSION,
    StationInput,
    minimum_curvature,
    result_to_dict,
    validate_stations,
)

TOL = 1e-9


def test_vertical_well_is_exact() -> None:
    r = minimum_curvature([StationInput(0, 0, 0), StationInput(1000, 0, 45)])
    assert abs(r.final_tvd - 1000.0) < TOL
    assert abs(r.final_northing) < 1e-12
    assert abs(r.final_easting) < 1e-12
    assert r.stations[-1].dogleg_severity == 0.0


def test_constant_inclination_closed_form() -> None:
    # straight hole at 30 deg: RF == 1, so TVD = MD*cos(30), N = MD*sin(30), E = 0
    r = minimum_curvature([StationInput(0, 30, 0), StationInput(1000, 30, 0)])
    assert abs(r.final_tvd - 1000 * math.cos(math.radians(30))) < TOL
    assert abs(r.final_northing - 1000 * math.sin(math.radians(30))) < TOL
    assert abs(r.final_easting) < TOL


def test_build_case_against_independent_vector_model() -> None:
    """0->1000 m, 0->30 deg, az 90: cross-check with an independent 3D rotation model."""
    r = minimum_curvature([StationInput(0, 0, 0), StationInput(1000, 30, 90)])
    # independent formulation: end-point displacement of a circular arc whose end
    # tangents are the station unit vectors and whose arc length is the course length.
    i2, a2 = math.radians(30), math.radians(90)
    # drilling direction in (NORTH, EAST, UP): UP component is -cos(inc)
    u1 = (0.0, 0.0, -1.0)
    u2 = (math.sin(i2) * math.cos(a2), math.sin(i2) * math.sin(a2), -math.cos(i2))
    beta = math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(u1, u2, strict=True)))))
    radius = 1000.0 / beta
    # displacement magnitude = 2*R*sin(beta/2); direction = normalized (u1 + u2)
    bis = tuple(u1[k] + u2[k] for k in range(3))
    bis_len = math.sqrt(sum(c * c for c in bis))
    disp = 2 * radius * math.sin(beta / 2)
    n, e, up = (disp * c / bis_len for c in bis)
    tvd = -up
    last = r.stations[-1]
    assert abs(last.easting - e) < 1e-6
    assert abs(last.northing - n) < 1e-6
    assert abs(last.tvd - tvd) < 1e-6
    assert abs(last.dogleg_severity - math.degrees(beta) / 1000.0) < TOL


def test_closure_consistency_and_vs_default() -> None:
    r = minimum_curvature(
        [StationInput(0, 0, 0), StationInput(500, 20, 10), StationInput(1200, 45, 80)],
        north_reference="true",
        datum="WGS84",
    )
    last = r.stations[-1]
    assert abs(last.closure_distance - math.hypot(last.northing, last.easting)) < TOL
    assert (
        abs(last.closure_azimuth_deg - math.degrees(math.atan2(last.easting, last.northing)) % 360)
        < TOL
    )
    assert r.vertical_section_azimuth_deg == last.closure_azimuth_deg
    assert any("closure azimuth" in a for a in r.assumptions)
    r2 = minimum_curvature(
        [StationInput(0, 0, 0), StationInput(500, 20, 10)], vertical_section_azimuth_deg=0.0
    )
    assert r2.vertical_section_azimuth_deg == 0.0
    assert abs(r2.stations[-1].vertical_section - r2.stations[-1].northing) < TOL


def test_unit_declaration_and_exact_cross_unit_normalization() -> None:
    with pytest.raises(ValidationError, match="unsupported MD unit"):
        minimum_curvature(
            [StationInput(0, 0, 0, md_unit="furlongs"), StationInput(1, 0, 0, md_unit="furlongs")]
        )
    metres = minimum_curvature([StationInput(0, 0, 0), StationInput(30.48, 10, 0)])
    assert metres.stations[-1].dogleg_severity_per_100ft == pytest.approx(
        metres.stations[-1].dogleg_severity * 30.48
    )
    feet = minimum_curvature(
        [StationInput(0, 0, 0, md_unit="ft"), StationInput(100, 10, 0, md_unit="ft")]
    )
    assert feet.stations[-1].dogleg_severity_per_30m == pytest.approx(
        feet.stations[-1].dogleg_severity * (30.0 / 0.3048)
    )
    assert feet.stations[-1].dogleg_severity_per_100ft == pytest.approx(
        feet.stations[-1].dogleg_severity * 100.0
    )


def test_explicit_tie_in_sets_absolute_origin_and_converts_units() -> None:
    result = minimum_curvature(
        [StationInput(0, 0, 0, md_unit="ft"), StationInput(100, 0, 0, md_unit="ft")],
        north_reference="grid",
        datum="owner-declared datum",
        tie_in={
            "tvd": 1000,
            "northing": 2000,
            "easting": 3000,
            "unit": "m",
            "coordinate_reference": "owner-declared CRS",
            "source_reference": "approved tie-in record",
        },
    )
    first, last = result.stations
    assert result.coordinate_mode == "ABSOLUTE"
    assert first.tvd == pytest.approx(1000 / 0.3048)
    assert first.northing == pytest.approx(2000 / 0.3048)
    assert first.easting == pytest.approx(3000 / 0.3048)
    assert last.tvd == pytest.approx(first.tvd + 100)
    assert result.coordinate_reference == "owner-declared CRS"
    assert result.tie_in and result.tie_in.source_reference == "approved tie-in record"


def test_absolute_coordinates_require_explicit_crs_datum_and_north_reference() -> None:
    with pytest.raises(ValidationError, match="tie-in CRS"):
        minimum_curvature(
            [StationInput(0, 0, 0), StationInput(100, 0, 0)],
            tie_in={"tvd": 0, "northing": 0, "easting": 0, "unit": "m", "coordinate_reference": ""},
        )
    with pytest.raises(ValidationError, match="north_reference"):
        minimum_curvature(
            [StationInput(0, 0, 0), StationInput(100, 0, 0)], north_reference="unspecified"
        )


def test_near_antiparallel_directions_are_refused() -> None:
    with pytest.raises(ValidationError, match="antiparallel"):
        minimum_curvature([StationInput(0, 0, 0), StationInput(100, 180, 0)])


def test_invalid_inputs_are_refused() -> None:
    issues = validate_stations(
        [StationInput(0, 0, 0), StationInput(500, 0, 0), StationInput(400, 0, 0)]
    )
    assert any("decreases" in i for i in issues)
    issues = validate_stations([StationInput(0, 0, 0), StationInput(0, 5, 5)])
    assert any("duplicate" in i for i in issues)
    issues = validate_stations([StationInput(0, 0, 0), StationInput(100, 181, 0)])
    assert any("inclination" in i for i in issues)
    issues = validate_stations([StationInput(0, 0, 0), StationInput(100, 10, 360)])
    assert any("azimuth" in i for i in issues)
    assert validate_stations([StationInput(0, 0, 0)]) != []
    with pytest.raises(ValidationError, match="failed validation"):
        minimum_curvature([StationInput(0, 0, 0), StationInput(100, 200, 0)])
    with pytest.raises(ValidationError):
        minimum_curvature([])


def test_result_serialization_roundtrip() -> None:
    r = minimum_curvature([StationInput(0, 0, 0), StationInput(1000, 30, 90)])
    payload = result_to_dict(r)
    assert payload["method_id"] == TRAJECTORY_METHOD_ID
    assert payload["method_version"] == TRAJECTORY_METHOD_VERSION
    assert len(payload["stations"]) == 2
    assert payload["assumptions"] and payload["stations"][-1]["tvd"] == r.final_tvd


def test_persisted_calculation_keeps_input_snapshot(workspace) -> None:
    """A recorded trajectory calculation is reproducible from its preserved inputs."""
    from drilling_intelligence.engineering.repository import EngineeringRepository
    from drilling_intelligence.engineering.service import (
        APPROVED_CALCULATION_METHODS,
        EngineeringService,
    )
    from drilling_intelligence.wells.repository import WellRepository

    assert TRAJECTORY_METHOD_ID in APPROVED_CALCULATION_METHODS
    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well(name="TRAJ-1")
        well_id = well.id
    service = EngineeringService.for_workspace(workspace)
    stations = [
        {"md": 0, "inclination_deg": 0, "azimuth_deg": 0, "md_unit": "m"},
        {"md": 1000, "inclination_deg": 30, "azimuth_deg": 90, "md_unit": "m"},
    ]
    calculation, created = service.record_trajectory_calculation(
        well_id=well_id, stations=stations, north_reference="grid", created_by="tester"
    )
    assert created
    assert (
        calculation.method_id == TRAJECTORY_METHOD_ID
        and calculation.method_version == TRAJECTORY_METHOD_VERSION
    )
    inputs = calculation.inputs
    replayed = minimum_curvature(
        [
            StationInput(
                md=station["md"],
                inclination_deg=station["inclination_deg"],
                azimuth_deg=station["azimuth_deg"],
                md_unit=station["md_unit"],
                source_reference=station["source_reference"],
            )
            for station in inputs["stations"]
        ],
        north_reference=inputs["north_reference"],
        datum=inputs["datum"],
        vertical_section_azimuth_deg=inputs["vertical_section_azimuth_deg"],
        tie_in=inputs["tie_in"],
    )
    assert abs(replayed.final_tvd - calculation.outputs["final_tvd"]) < 1e-9
    assert calculation.outputs["md_unit"] == "m"
    with workspace.database.read_only() as session:
        back = EngineeringRepository(session).get_calculation(calculation.id)
    assert back.outputs["final_tvd"] == calculation.outputs["final_tvd"]
    assert back.validation["qualification_status"] == "NOT_QUALIFIED"
    assert back.inputs["stations"] == calculation.inputs["stations"]
