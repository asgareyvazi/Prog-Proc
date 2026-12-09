"""Multi-speed rotational-viscometer rheology fits with explicit geometry and limits.

Only the declared FANN R1-B1 geometry uses the conventional factors (1.703 s-1/rpm
and 0.5107 Pa per dial unit). Other geometries are retained as raw observations but
refused for shear-rate model fitting until their conversion is explicitly implemented.
These deterministic fits report residuals; none of them independently qualifies a mud.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from ..core.errors import ValidationError
from .mud_rheology import bingham_from_600_300

FANN_R1_B1_SHEAR_RATE_PER_RPM = 1.703
FANN_R1_B1_STRESS_PA_PER_DIAL = 0.5107
SUPPORTED_RPM = frozenset({600, 300, 200, 100, 60, 30})


@dataclass(frozen=True)
class RheologyFit:
    method_id: str
    method_version: str
    model: str
    instrument_geometry: str
    conversion_basis: str
    parameters: Mapping[str, Mapping[str, float | str]]
    points_supplied: int
    points_used: int
    excluded_zero_readings_rpm: tuple[int, ...]
    fit_metrics: Mapping[str, float | int | None]
    fit_assessment: str
    assumptions: tuple[str, ...]
    warnings: tuple[str, ...]
    qualification_status: str = "NOT_QUALIFIED"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _number(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValidationError(f"{label} must be finite numeric data") from exc
    if not math.isfinite(result):
        raise ValidationError(f"{label} must be finite numeric data")
    return result


def _linear_fit(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float]:
    n = len(xs)
    if n < 2:
        raise ValidationError("at least two points are required for regression")
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    denom = sum((x - mean_x) ** 2 for x in xs)
    if denom <= 0:
        raise ValidationError("fit points do not span independent shear rates")
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)) / denom
    return mean_y - slope * mean_x, slope


def _metrics(actual: Sequence[float], predicted: Sequence[float]) -> dict[str, float | int | None]:
    if len(actual) != len(predicted) or not actual:
        raise ValidationError("fit residuals could not be evaluated")
    n = len(actual)
    mean = sum(actual) / n
    sse = sum((a - p) ** 2 for a, p in zip(actual, predicted, strict=True))
    sst = sum((a - mean) ** 2 for a in actual)
    max_relative = max(
        (abs(a - p) / abs(a) for a, p in zip(actual, predicted, strict=True) if a), default=0.0
    )
    return {
        "n": n,
        "rmse_pa": math.sqrt(sse / n),
        "mean_absolute_error_pa": sum(abs(a - p) for a, p in zip(actual, predicted, strict=True))
        / n,
        "r_squared": None if sst <= 0 else 1.0 - sse / sst,
        "maximum_absolute_relative_error_fraction": max_relative,
        "sum_squared_error_pa2": sse,
    }


def fit_rheology(
    readings: Mapping[int | str, Any],
    *,
    model: str,
    instrument_geometry: str,
    instrument_model: str,
) -> RheologyFit:
    """Fit a supported model from raw RPM/dial pairs.

    ``model`` is one of ``BINGHAM_PLASTIC``, ``POWER_LAW``, ``HERSCHEL_BULKLEY`` or
    ``NEWTONIAN``. Bingham may use the preserved 600/300 two-point method. Other fits
    need at least three positive points (four for Herschel-Bulkley). The optimizer is
    deterministic log-linear regression; H-B yield stress is a one-dimensional
    golden-section minimization over the measured stress interval.
    """
    model_key = str(model or "").strip().upper()
    if model_key not in {"BINGHAM_PLASTIC", "POWER_LAW", "HERSCHEL_BULKLEY", "NEWTONIAN"}:
        raise ValidationError("unsupported rheology model", model=model_key)
    instrument = str(instrument_model or "").strip()
    if not instrument:
        raise ValidationError("instrument model must be declared")
    if str(instrument_geometry or "").strip().upper() != "FANN_R1_B1":
        raise ValidationError(
            "this fit requires the explicitly selected FANN_R1_B1 cup/bob geometry; other geometries are stored raw only",
            supported_geometry="FANN_R1_B1",
        )
    parsed: dict[int, float] = {}
    for raw_rpm, raw_dial in readings.items():
        try:
            rpm = int(raw_rpm)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValidationError(
                "RPM must be an integer supported speed", rpm=repr(raw_rpm)
            ) from exc
        if rpm not in SUPPORTED_RPM:
            raise ValidationError(
                "unsupported viscometer speed", rpm=rpm, supported=sorted(SUPPORTED_RPM)
            )
        if rpm in parsed:
            raise ValidationError("duplicate viscometer speed", rpm=rpm)
        dial = _number(raw_dial, f"{rpm} rpm dial reading")
        if dial < 0:
            raise ValidationError("dial readings cannot be negative", rpm=rpm, value=dial)
        parsed[rpm] = dial
    if len(parsed) < 2:
        raise ValidationError("at least two raw RPM readings are required")
    if model_key == "BINGHAM_PLASTIC" and len(parsed) == 2:
        if set(parsed) != {600, 300}:
            raise ValidationError(
                "the preserved two-point Bingham method requires exactly 600 and 300 rpm"
            )
        result = bingham_from_600_300(parsed[600], parsed[300])
        return RheologyFit(
            method_id=result.method_id,
            method_version=result.method_version,
            model=model_key,
            instrument_geometry="FANN_R1_B1",
            conversion_basis="Conventional two-point 600/300 dial arithmetic; exact R1-B1 fit conversion not performed.",
            parameters={
                "plastic_viscosity": {"value": result.plastic_viscosity_cp, "unit": "cP"},
                "yield_point": {
                    "value": result.yield_point_lb_per_100ft2,
                    "unit": "lb/100ft2 dial-equivalent",
                },
            },
            points_supplied=2,
            points_used=2,
            excluded_zero_readings_rpm=(),
            fit_metrics={"n": 2, "rmse_pa": None, "r_squared": None},
            fit_assessment="NOT_A_CURVE_FIT_TWO_POINT_ARITHMETIC",
            assumptions=result.assumptions,
            warnings=result.warnings,
        )

    points = [
        (rpm, dial, rpm * FANN_R1_B1_SHEAR_RATE_PER_RPM, dial * FANN_R1_B1_STRESS_PA_PER_DIAL)
        for rpm, dial in sorted(parsed.items(), reverse=True)
    ]
    positive = [point for point in points if point[1] > 0]
    excluded_zero = tuple(point[0] for point in points if point[1] == 0)
    minimum = 4 if model_key == "HERSCHEL_BULKLEY" else 3
    if len(positive) < minimum:
        raise ValidationError(
            "insufficient positive independent readings for requested model fit",
            model=model_key,
            minimum_positive_points=minimum,
            available_positive_points=len(positive),
        )
    gamma = [point[2] for point in positive]
    tau = [point[3] for point in positive]

    if model_key == "BINGHAM_PLASTIC":
        intercept, slope = _linear_fit(gamma, tau)
        if slope <= 0 or intercept < 0:
            raise ValidationError(
                "multi-point Bingham fit implies non-positive PV or negative yield stress",
                fitted_pv_pa_s=slope,
                fitted_yield_stress_pa=intercept,
            )
        predicted = [intercept + slope * value for value in gamma]
        parameters = {
            "plastic_viscosity": {"value": slope * 1000.0, "unit": "cP"},
            "yield_point": {
                "value": intercept / FANN_R1_B1_STRESS_PA_PER_DIAL,
                "unit": "lb/100ft2 dial-equivalent",
            },
            "yield_stress": {"value": intercept, "unit": "Pa"},
        }
        method_id = "mud.rheology.bingham_multipoint"
    elif model_key == "NEWTONIAN":
        denominator = sum(value * value for value in gamma)
        if denominator <= 0:
            raise ValidationError("Newtonian fit has no non-zero shear-rate span")
        slope = sum(g * t for g, t in zip(gamma, tau, strict=True)) / denominator
        if slope <= 0:
            raise ValidationError("Newtonian fit implies non-positive dynamic viscosity")
        predicted = [slope * value for value in gamma]
        parameters = {"dynamic_viscosity": {"value": slope, "unit": "Pa.s"}}
        method_id = "mud.rheology.newtonian_zero_intercept_fit"
    elif model_key == "POWER_LAW":
        log_gamma = [math.log(value) for value in gamma]
        log_tau = [math.log(value) for value in tau]
        log_k, exponent = _linear_fit(log_gamma, log_tau)
        consistency = math.exp(log_k)
        if consistency <= 0 or exponent <= 0:
            raise ValidationError(
                "Power Law fit implies non-positive K or n", K=consistency, n=exponent
            )
        predicted = [consistency * value**exponent for value in gamma]
        parameters = {
            "consistency_index": {"value": consistency, "unit": "Pa.s^n"},
            "flow_behavior_index": {"value": exponent, "unit": "dimensionless"},
        }
        method_id = "mud.rheology.power_law_log_fit"
    else:
        max_tau_y = min(tau) * (1.0 - 1e-9)

        def regression_for(tau_y: float) -> tuple[float, float, list[float], float]:
            ys = [math.log(value - tau_y) for value in tau]
            intercept, exponent = _linear_fit([math.log(value) for value in gamma], ys)
            consistency = math.exp(intercept)
            predicted_local = [tau_y + consistency * value**exponent for value in gamma]
            error = sum(
                (actual - fit) ** 2 for actual, fit in zip(tau, predicted_local, strict=True)
            )
            return consistency, exponent, predicted_local, error

        left, right = 0.0, max_tau_y
        ratio = (math.sqrt(5.0) - 1.0) / 2.0
        x1 = right - ratio * (right - left)
        x2 = left + ratio * (right - left)
        e1 = regression_for(x1)[3]
        e2 = regression_for(x2)[3]
        for _ in range(100):
            if e1 <= e2:
                right, x2, e2 = x2, x1, e1
                x1 = right - ratio * (right - left)
                e1 = regression_for(x1)[3]
            else:
                left, x1, e1 = x1, x2, e2
                x2 = left + ratio * (right - left)
                e2 = regression_for(x2)[3]
        candidates = (0.0, (left + right) / 2.0)
        tau_y = min(candidates, key=lambda value: regression_for(value)[3])
        consistency, exponent, predicted, _ = regression_for(tau_y)
        if consistency <= 0 or exponent <= 0 or tau_y < 0:
            raise ValidationError("Herschel-Bulkley fit did not converge to physical parameters")
        parameters = {
            "yield_stress": {"value": tau_y, "unit": "Pa"},
            "consistency_index": {"value": consistency, "unit": "Pa.s^n"},
            "flow_behavior_index": {"value": exponent, "unit": "dimensionless"},
        }
        method_id = "mud.rheology.herschel_bulkley_golden_section_log_fit"

    return RheologyFit(
        method_id=method_id,
        method_version="1",
        model=model_key,
        instrument_geometry="FANN_R1_B1",
        conversion_basis=(
            f"Shear rate = RPM × {FANN_R1_B1_SHEAR_RATE_PER_RPM} s-1/rpm; "
            f"shear stress = dial × {FANN_R1_B1_STRESS_PA_PER_DIAL} Pa/dial; R1-B1 only."
        ),
        parameters=parameters,
        points_supplied=len(parsed),
        points_used=len(positive),
        excluded_zero_readings_rpm=excluded_zero,
        fit_metrics=_metrics(tau, predicted),
        fit_assessment="RESIDUALS_REPORTED; MODEL_ADEQUACY_AND_FIELD_QUALIFICATION_REQUIRE_ENGINEERING_REVIEW",
        assumptions=(
            "Readings are contemporaneous dial values from one sample and instrument geometry.",
            "R1-B1 conversion factors are applied only because that geometry was explicitly selected.",
            "The fitted model is evaluated only at measured shear rates; no extrapolation validity is asserted.",
            "Zero dial readings are excluded from log-space fits and explicitly listed in the result.",
        ),
        warnings=(
            "EXECUTABLE_NOT_QUALIFIED: instrument calibration and source readings are not independently verified.",
            "Fit metrics do not prove the constitutive model is physically adequate outside the measured points.",
            "Temperature correction, thixotropy, gel behavior, wall slip, and instrument-specific correction are not modeled.",
        ),
    )
