"""Independent synthetic vectors for six-speed rheology model fitting."""

from __future__ import annotations

import pytest

from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.engineering.mud_rheology import bingham_from_600_300
from drilling_intelligence.engineering.rheology_models import (
    FANN_R1_B1_SHEAR_RATE_PER_RPM,
    FANN_R1_B1_STRESS_PA_PER_DIAL,
    fit_rheology,
)


def _dial_values(stress_fn):
    return {
        rpm: stress_fn(rpm * FANN_R1_B1_SHEAR_RATE_PER_RPM) / FANN_R1_B1_STRESS_PA_PER_DIAL
        for rpm in (600, 300, 200, 100, 60, 30)
    }


def test_preserved_two_point_bingham_is_arithmetic_not_a_curve_fit() -> None:
    fit = fit_rheology(
        {600: 80, 300: 55},
        model="BINGHAM_PLASTIC",
        instrument_geometry="FANN_R1_B1",
        instrument_model="Declared Fann-type six-speed viscometer",
    )
    assert fit.method_id == "mud.rheology.bingham_600_300"
    assert fit.parameters["plastic_viscosity"]["value"] == 25
    assert fit.parameters["yield_point"]["value"] == 30
    assert fit.fit_assessment == "NOT_A_CURVE_FIT_TWO_POINT_ARITHMETIC"
    assert fit.qualification_status == "NOT_QUALIFIED"
    assert bingham_from_600_300(80, 55).yield_point_lb_per_100ft2 == 30


def test_multipoint_bingham_recovers_known_constitutive_parameters() -> None:
    mu = 0.025
    tau_y = 7.5
    readings = _dial_values(lambda gamma: tau_y + mu * gamma)
    fit = fit_rheology(
        readings,
        model="BINGHAM_PLASTIC",
        instrument_geometry="FANN_R1_B1",
        instrument_model="synthetic instrument",
    )
    assert fit.method_id == "mud.rheology.bingham_multipoint"
    assert fit.parameters["plastic_viscosity"]["value"] == pytest.approx(25.0, rel=1e-8)
    assert fit.parameters["yield_stress"]["value"] == pytest.approx(tau_y, rel=1e-8)
    assert fit.fit_metrics["rmse_pa"] == pytest.approx(0.0, abs=1e-8)
    assert fit.points_used == 6
    assert fit.qualification_status == "NOT_QUALIFIED"


def test_power_law_fit_reports_residuals_and_recovers_parameter_units() -> None:
    consistency = 0.4
    exponent = 0.62
    readings = _dial_values(lambda gamma: consistency * gamma**exponent)
    fit = fit_rheology(
        readings,
        model="POWER_LAW",
        instrument_geometry="FANN_R1_B1",
        instrument_model="synthetic instrument",
    )
    assert fit.parameters["consistency_index"]["value"] == pytest.approx(consistency, rel=1e-8)
    assert fit.parameters["flow_behavior_index"]["value"] == pytest.approx(exponent, rel=1e-8)
    assert fit.fit_metrics["r_squared"] == pytest.approx(1.0, abs=1e-12)
    assert "MODEL_ADEQUACY" in fit.fit_assessment


def test_herschel_bulkley_fit_recovers_yield_consistency_and_exponent() -> None:
    tau_y = 2.0
    consistency = 0.35
    exponent = 0.72
    readings = _dial_values(lambda gamma: tau_y + consistency * gamma**exponent)
    fit = fit_rheology(
        readings,
        model="HERSCHEL_BULKLEY",
        instrument_geometry="FANN_R1_B1",
        instrument_model="synthetic instrument",
    )
    assert fit.parameters["yield_stress"]["value"] == pytest.approx(tau_y, rel=1e-5, abs=1e-6)
    assert fit.parameters["consistency_index"]["value"] == pytest.approx(consistency, rel=1e-5)
    assert fit.parameters["flow_behavior_index"]["value"] == pytest.approx(exponent, rel=1e-5)
    assert fit.fit_metrics["rmse_pa"] == pytest.approx(0.0, abs=1e-6)


def test_newtonian_fit_and_data_sufficiency_boundaries() -> None:
    mu = 0.003
    readings = _dial_values(lambda gamma: mu * gamma)
    fit = fit_rheology(
        readings,
        model="NEWTONIAN",
        instrument_geometry="FANN_R1_B1",
        instrument_model="synthetic instrument",
    )
    assert fit.parameters["dynamic_viscosity"]["value"] == pytest.approx(mu, rel=1e-8)
    with pytest.raises(ValidationError, match="insufficient positive"):
        fit_rheology(
            {600: 10, 300: 5},
            model="POWER_LAW",
            instrument_geometry="FANN_R1_B1",
            instrument_model="synthetic instrument",
        )
    with pytest.raises(ValidationError, match="requires exactly 600 and 300"):
        fit_rheology(
            {600: 10, 200: 7},
            model="BINGHAM_PLASTIC",
            instrument_geometry="FANN_R1_B1",
            instrument_model="synthetic instrument",
        )


def test_other_geometry_is_raw_only_until_its_conversion_is_implemented() -> None:
    with pytest.raises(ValidationError, match="requires the explicitly selected"):
        fit_rheology(
            {600: 10, 300: 8, 200: 7},
            model="POWER_LAW",
            instrument_geometry="DECLARED_OTHER",
            instrument_model="other instrument",
        )


def test_zero_values_are_retained_as_excluded_fit_points() -> None:
    readings = _dial_values(lambda gamma: 0.25 * gamma**0.5)
    readings[30] = 0.0
    fit = fit_rheology(
        readings,
        model="POWER_LAW",
        instrument_geometry="FANN_R1_B1",
        instrument_model="synthetic instrument",
    )
    assert fit.points_supplied == 6
    assert fit.points_used == 5
    assert fit.excluded_zero_readings_rpm == (30,)
