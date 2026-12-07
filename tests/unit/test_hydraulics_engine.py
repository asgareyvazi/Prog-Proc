"""Reference checks for laminar pipe/annulus and bit pressure balance."""

from __future__ import annotations

import math

import pytest

from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.engineering.hydraulics import HydraulicFluid, calculate_hydraulics


def _segments():
    return [
        {
            "kind": "PIPE",
            "label": "drillpipe bore",
            "length_m": 10.0,
            "pipe_internal_diameter_m": 0.1,
        },
        {
            "kind": "ANNULUS",
            "label": "concentric annulus",
            "length_m": 10.0,
            "annulus_inner_diameter_m": 0.05,
            "annulus_outer_diameter_m": 0.1,
        },
    ]


def test_newtonian_laminar_pipe_annulus_bit_and_ecd_match_independent_equations() -> None:
    flow = 1e-5
    density = 1000.0
    viscosity = 0.001
    tvd = 1000.0
    outer = 0.1
    inner = 0.05
    result = calculate_hydraulics(
        flow_rate_m3_s=flow,
        fluid=HydraulicFluid("NEWTONIAN", density, dynamic_viscosity_pa_s=viscosity),
        segments=_segments(),
        bottom_tvd_m=tvd,
        bit_nozzles_mm=[10.0],
        nozzle_discharge_coefficient=0.9,
        surface_pressure_loss_pa=1000.0,
        pump_max_pressure_pa=1_000_000.0,
        pump_max_flow_m3_s=2e-5,
    )
    pipe_velocity = flow / (math.pi * 0.1**2 / 4.0)
    expected_pipe = 32.0 * viscosity * pipe_velocity * 10.0 / 0.1**2
    annulus_conductance = (
        math.pi
        * (
            (outer / 2.0) ** 4
            - (inner / 2.0) ** 4
            - ((outer / 2.0) ** 2 - (inner / 2.0) ** 2) ** 2 / math.log(outer / inner)
        )
        / (8.0 * viscosity)
    )
    expected_annulus = flow / annulus_conductance * 10.0
    nozzle_area = math.pi * 0.01**2 / 4.0
    nozzle_velocity = flow / nozzle_area
    expected_bit = density * nozzle_velocity**2 / (2 * 0.9**2)
    assert result.pipe_friction_pressure_pa == pytest.approx(expected_pipe, rel=1e-12)
    assert result.annular_friction_pressure_pa == pytest.approx(expected_annulus, rel=1e-12)
    assert result.bit_nozzle_pressure_drop_pa == pytest.approx(expected_bit, rel=1e-12)
    assert result.total_system_pressure_pa == pytest.approx(
        expected_pipe + expected_annulus + expected_bit + 1000.0
    )
    assert result.bottom_e_c_d_kg_m3 == pytest.approx(density + expected_annulus / (9.80665 * tvd))
    assert result.bottom_e_c_d_ppg == pytest.approx(result.bottom_e_c_d_kg_m3 * 0.008345404)
    assert result.pump_pressure_limit_status == "WITHIN_STATED_LIMIT"
    assert result.pump_flow_limit_status == "WITHIN_STATED_LIMIT"
    assert result.execution_status == "EXECUTED"
    assert result.qualification_status == "NOT_QUALIFIED"
    assert result.approval_status == "NOT_REQUESTED"
    assert result.field_use_authorization == "NOT_AUTHORIZED"


def test_bingham_pipe_solution_matches_buckingham_reiner_reference_vector() -> None:
    radius = 0.05
    wall_stress = 20.0
    yield_stress = 5.0
    plastic_viscosity = 0.02
    length = 10.0
    ratio = yield_stress / wall_stress
    flow = (
        math.pi
        * radius**3
        * wall_stress
        / (4.0 * plastic_viscosity)
        * (1.0 - 4.0 * ratio / 3.0 + ratio**4 / 3.0)
    )
    result = calculate_hydraulics(
        flow_rate_m3_s=flow,
        fluid=HydraulicFluid(
            "BINGHAM_PLASTIC",
            1200,
            plastic_viscosity_pa_s=plastic_viscosity,
            yield_stress_pa=yield_stress,
        ),
        segments=[
            {
                "kind": "PIPE",
                "label": "Bingham tube",
                "length_m": length,
                "pipe_internal_diameter_m": 2 * radius,
            },
            {
                "kind": "ANNULUS",
                "label": "wide concentric return reference",
                "length_m": 1.0,
                "annulus_inner_diameter_m": 0.1,
                "annulus_outer_diameter_m": 1.0,
            },
        ],
        bottom_tvd_m=100,
        bit_nozzles_mm=[40],
        nozzle_discharge_coefficient=0.95,
    )
    expected_pipe = 2.0 * wall_stress / radius * length
    assert result.segments[0].friction_pressure_drop_pa == pytest.approx(expected_pipe, rel=2e-8)
    assert (
        result.segments[0].friction_method == "CONSTITUTIVE_NUMERICAL_PIPE_LAMINAR_BINGHAM_PLASTIC"
    )


def test_zero_yield_bingham_annulus_converges_to_newtonian_exact_solution() -> None:
    flow = 1e-5
    segments = _segments()[1:]
    bingham = calculate_hydraulics(
        flow_rate_m3_s=flow,
        fluid=HydraulicFluid(
            "BINGHAM_PLASTIC", 1000, plastic_viscosity_pa_s=0.001, yield_stress_pa=0
        ),
        segments=[
            *segments,
            {"kind": "PIPE", "label": "pipe", "length_m": 1, "pipe_internal_diameter_m": 0.1},
        ],
        bottom_tvd_m=100,
        bit_nozzles_mm=[30],
        nozzle_discharge_coefficient=1,
    )
    newtonian_annulus = calculate_hydraulics(
        flow_rate_m3_s=flow,
        fluid=HydraulicFluid("NEWTONIAN", 1000, dynamic_viscosity_pa_s=0.001),
        segments=[
            *segments,
            {"kind": "PIPE", "label": "pipe", "length_m": 1, "pipe_internal_diameter_m": 0.1},
        ],
        bottom_tvd_m=100,
        bit_nozzles_mm=[30],
        nozzle_discharge_coefficient=1,
    )
    assert bingham.annular_friction_pressure_pa == pytest.approx(
        newtonian_annulus.annular_friction_pressure_pa, rel=2e-4
    )


def test_missing_geometry_turbulent_newtonian_and_nozzles_are_refused() -> None:
    with pytest.raises(ValidationError, match="at least one explicit"):
        calculate_hydraulics(
            flow_rate_m3_s=1e-5,
            fluid=HydraulicFluid("NEWTONIAN", 1000, dynamic_viscosity_pa_s=0.001),
            segments=[],
            bottom_tvd_m=100,
            bit_nozzles_mm=[10],
            nozzle_discharge_coefficient=0.9,
        )
    with pytest.raises(ValidationError, match="outside the implemented laminar method"):
        calculate_hydraulics(
            flow_rate_m3_s=0.001,
            fluid=HydraulicFluid("NEWTONIAN", 1000, dynamic_viscosity_pa_s=0.001),
            segments=_segments(),
            bottom_tvd_m=100,
            bit_nozzles_mm=[10],
            nozzle_discharge_coefficient=0.9,
        )
    with pytest.raises(ValidationError, match="explicit bit nozzle diameters"):
        calculate_hydraulics(
            flow_rate_m3_s=1e-5,
            fluid=HydraulicFluid("NEWTONIAN", 1000, dynamic_viscosity_pa_s=0.001),
            segments=_segments(),
            bottom_tvd_m=100,
            bit_nozzles_mm=[],
            nozzle_discharge_coefficient=0.9,
        )


def test_laminar_non_newtonian_result_never_claims_transition_screening() -> None:
    result = calculate_hydraulics(
        flow_rate_m3_s=1e-5,
        fluid=HydraulicFluid("POWER_LAW", 1100, consistency_pa_s_n=0.2, flow_behavior_index=0.7),
        segments=_segments(),
        bottom_tvd_m=1000,
        bit_nozzles_mm=[10],
        nozzle_discharge_coefficient=0.8,
    )
    assert result.segments[0].reynolds_number is None
    assert result.segments[0].flow_regime == "LAMINAR_EQUATIONS_ASSUMED_TRANSITION_UNCHECKED"
    assert any("transition screening" in warning.lower() for warning in result.warnings)
