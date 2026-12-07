"""Transparent steady laminar drilling-hydraulics methods (V1, NOT_QUALIFIED).

The implemented cross-section solver covers fully developed, single-phase, concentric
pipe/annular flow for Newtonian, Bingham Plastic, Power Law, and Herschel-Bulkley
constitutive equations. It numerically solves momentum balance and no-slip wall
conditions. It explicitly does NOT implement turbulent flow, eccentric annuli, rotation,
cuttings transport, transient/surge-swab behavior, surface-system correlations, or
thermal/thixotropic effects. It refuses a Newtonian case outside the stated laminar
screen rather than extrapolating the laminar equation.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from ..core.errors import ValidationError

HYDRAULICS_METHOD_ID = "hydraulics.steady_laminar_pipe_annulus_nozzles"
HYDRAULICS_METHOD_VERSION = "1"
_GRAVITY_M_S2 = 9.80665
_PPG_PER_KG_M3 = 0.008345404
_PA_PER_PSI = 6894.757293168


@dataclass(frozen=True)
class HydraulicFluid:
    model: str
    density_kg_m3: float
    dynamic_viscosity_pa_s: float | None = None
    plastic_viscosity_pa_s: float | None = None
    yield_stress_pa: float | None = None
    consistency_pa_s_n: float | None = None
    flow_behavior_index: float | None = None


@dataclass(frozen=True)
class SegmentHydraulics:
    sequence: int
    kind: str
    label: str
    length_m: float
    flow_area_m2: float
    average_velocity_m_s: float
    reynolds_number: float | None
    flow_regime: str
    friction_gradient_pa_m: float
    friction_pressure_drop_pa: float
    friction_method: str
    assumptions: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class HydraulicsResult:
    method_id: str
    method_version: str
    rheology_model: str
    flow_rate_m3_s: float
    density_kg_m3: float
    segments: tuple[SegmentHydraulics, ...]
    pipe_friction_pressure_pa: float
    annular_friction_pressure_pa: float
    bit_nozzle_pressure_drop_pa: float
    stated_surface_pressure_loss_pa: float | None
    downhole_pressure_subtotal_pa: float
    total_system_pressure_pa: float | None
    annular_velocity_by_segment_m_s: tuple[float, ...]
    bottom_tvd_m: float
    bottom_e_c_d_kg_m3: float
    bottom_e_c_d_ppg: float
    nozzle_total_flow_area_m2: float
    nozzle_exit_velocity_m_s: float
    bit_hydraulic_power_kw: float
    total_hydraulic_power_kw: float
    pump_pressure_limit_status: str
    pump_flow_limit_status: str
    execution_status: str
    input_validation_status: str
    qualification_status: str
    approval_status: str
    field_use_authorization: str
    assumptions: tuple[str, ...]
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _positive(value: Any, label: str, *, allow_zero: bool = False) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValidationError(f"{label} must be finite numeric data") from exc
    if not math.isfinite(number) or (number < 0 if allow_zero else number <= 0):
        relation = "non-negative" if allow_zero else "positive"
        raise ValidationError(f"{label} must be finite and {relation}", value=repr(value))
    return number


def _signed_shear_rate(stress_pa: float, fluid: HydraulicFluid) -> float:
    """Inverse of the selected generalized-Newtonian/yield constitutive relation."""
    model = fluid.model.upper()
    magnitude = abs(stress_pa)
    sign = 1.0 if stress_pa >= 0 else -1.0
    if model == "NEWTONIAN":
        mu = _positive(fluid.dynamic_viscosity_pa_s, "Newtonian dynamic viscosity")
        return stress_pa / mu
    if model == "BINGHAM_PLASTIC":
        mu = _positive(fluid.plastic_viscosity_pa_s, "Bingham plastic viscosity")
        tau_y = _positive(fluid.yield_stress_pa, "Bingham yield stress", allow_zero=True)
        return sign * max(0.0, magnitude - tau_y) / mu
    if model == "POWER_LAW":
        k = _positive(fluid.consistency_pa_s_n, "Power Law consistency index")
        n = _positive(fluid.flow_behavior_index, "Power Law flow behavior index")
        return sign * (magnitude / k) ** (1.0 / n) if magnitude else 0.0
    if model == "HERSCHEL_BULKLEY":
        k = _positive(fluid.consistency_pa_s_n, "Herschel-Bulkley consistency index")
        n = _positive(fluid.flow_behavior_index, "Herschel-Bulkley flow behavior index")
        tau_y = _positive(fluid.yield_stress_pa, "Herschel-Bulkley yield stress", allow_zero=True)
        return sign * (max(0.0, magnitude - tau_y) / k) ** (1.0 / n)
    raise ValidationError("unsupported hydraulics rheology model", model=fluid.model)


def _simpson(function, lower: float, upper: float, intervals: int = 240) -> float:
    if intervals % 2:
        intervals += 1
    step = (upper - lower) / intervals
    total = function(lower) + function(upper)
    for index in range(1, intervals):
        total += (4.0 if index % 2 else 2.0) * function(lower + index * step)
    return total * step / 3.0


def _flow_in_pipe_for_gradient(gradient: float, radius: float, fluid: HydraulicFluid) -> float:
    # tau(r) = G*r/2 and Q = pi * integral(gamma_dot(r) * r^2 dr).
    return math.pi * _simpson(
        lambda radius_at: _signed_shear_rate(gradient * radius_at / 2.0, fluid) * radius_at**2,
        0.0,
        radius,
    )


def _flow_in_annulus_for_gradient(
    gradient: float, inner_radius: float, outer_radius: float, fluid: HydraulicFluid
) -> float:
    """Numerically solve annular stress constant from both no-slip wall conditions."""
    intervals = 240
    step = (outer_radius - inner_radius) / intervals

    def stress(radius: float, constant: float) -> float:
        return constant / radius - gradient * radius / 2.0

    def wall_integral(constant: float) -> float:
        return _simpson(
            lambda radius: _signed_shear_rate(stress(radius, constant), fluid),
            inner_radius,
            outer_radius,
            intervals,
        )

    low = gradient * inner_radius**2 / 2.0
    high = gradient * outer_radius**2 / 2.0
    # Yield-stress fluids can have an unyielded annulus at low gradients; that
    # is a valid zero-flow state while the outer pressure-gradient solve brackets.
    low_value = wall_integral(low)
    high_value = wall_integral(high)
    if low_value == 0.0 or high_value == 0.0:
        return 0.0
    # At low, the gap shears in the negative direction; at high, it shears positive.
    if low_value > 0 or high_value < 0:
        raise ValidationError(
            "annulus no-slip stress solve could not bracket the integration constant"
        )
    for _ in range(64):
        middle = (low + high) / 2.0
        if wall_integral(middle) > 0:
            high = middle
        else:
            low = middle
    constant = (low + high) / 2.0

    # Integrate signed shear rate across the gap to recover velocity; the stress solve
    # makes both wall velocities zero (within quadrature tolerance).
    velocity = 0.0
    previous_velocity = 0.0
    previous_radius = inner_radius
    previous_rate = _signed_shear_rate(stress(inner_radius, constant), fluid)
    weighted = 0.0
    for index in range(1, intervals + 1):
        radius = inner_radius + index * step
        rate = _signed_shear_rate(stress(radius, constant), fluid)
        velocity += (previous_rate + rate) * step / 2.0
        weighted += (previous_velocity * previous_radius + velocity * radius) * step / 2.0
        previous_radius, previous_rate, previous_velocity = radius, rate, velocity
    return 2.0 * math.pi * weighted


def _solve_gradient(flow_rate: float, flow_for_gradient, *, label: str) -> float:
    lower = 0.0
    upper = 1.0
    q_upper = flow_for_gradient(upper)
    for _ in range(80):
        if q_upper >= flow_rate:
            break
        upper *= 2.0
        q_upper = flow_for_gradient(upper)
    else:
        raise ValidationError(f"{label} pressure-gradient solve did not bracket a solution")
    for _ in range(72):
        middle = (lower + upper) / 2.0
        if flow_for_gradient(middle) < flow_rate:
            lower = middle
        else:
            upper = middle
    return (lower + upper) / 2.0


def _segment_result(
    sequence: int,
    segment: Mapping[str, Any],
    *,
    flow_rate: float,
    fluid: HydraulicFluid,
) -> SegmentHydraulics:
    kind = str(segment.get("kind") or "").upper()
    label = str(segment.get("label") or "").strip()
    length = _positive(segment.get("length_m"), f"segment {sequence} length")
    if not label:
        raise ValidationError(
            "each hydraulic segment requires a descriptive label", sequence=sequence
        )
    model = fluid.model.upper()
    assumptions = ["Steady, fully developed, single-phase laminar flow with no slip."]
    if kind == "PIPE":
        diameter = _positive(segment.get("pipe_internal_diameter_m"), f"{label} pipe ID")
        area = math.pi * diameter**2 / 4.0
        velocity = flow_rate / area
        if model == "NEWTONIAN":
            viscosity = _positive(fluid.dynamic_viscosity_pa_s, "Newtonian dynamic viscosity")
            reynolds = fluid.density_kg_m3 * velocity * diameter / viscosity
            if reynolds >= 2100.0:
                raise ValidationError(
                    "Newtonian pipe Reynolds number is outside the implemented laminar method; turbulent correlations are not implemented",
                    segment=label,
                    reynolds_number=reynolds,
                )
            gradient = 32.0 * viscosity * velocity / diameter**2
            friction_method = "HAGEN_POISEUILLE_NEWTONIAN_PIPE_LAMINAR"
        else:
            reynolds = None
            gradient = _solve_gradient(
                flow_rate,
                lambda trial: _flow_in_pipe_for_gradient(trial, diameter / 2.0, fluid),
                label=label,
            )
            friction_method = f"CONSTITUTIVE_NUMERICAL_PIPE_LAMINAR_{model}"
            assumptions.append(
                "Flow transition is not screened with a qualified generalized Reynolds correlation."
            )
        regime = (
            "LAMINAR_NEWTONIAN_SCREENED"
            if reynolds is not None
            else "LAMINAR_EQUATIONS_ASSUMED_TRANSITION_UNCHECKED"
        )
    elif kind == "ANNULUS":
        inner = _positive(
            segment.get("annulus_inner_diameter_m"), f"{label} annulus inner diameter"
        )
        outer = _positive(
            segment.get("annulus_outer_diameter_m"), f"{label} annulus outer diameter"
        )
        if outer <= inner:
            raise ValidationError(
                "annulus outer diameter must exceed inner diameter", segment=label
            )
        area = math.pi * (outer**2 - inner**2) / 4.0
        velocity = flow_rate / area
        hydraulic_diameter = outer - inner
        if model == "NEWTONIAN":
            viscosity = _positive(fluid.dynamic_viscosity_pa_s, "Newtonian dynamic viscosity")
            reynolds = fluid.density_kg_m3 * velocity * hydraulic_diameter / viscosity
            if reynolds >= 2100.0:
                raise ValidationError(
                    "Newtonian annulus Reynolds screen is outside the implemented laminar method; turbulent flow is not implemented",
                    segment=label,
                    reynolds_number=reynolds,
                )
            logarithm = math.log(outer / inner)
            conductance = (
                math.pi
                * (
                    (outer / 2.0) ** 4
                    - (inner / 2.0) ** 4
                    - ((outer / 2.0) ** 2 - (inner / 2.0) ** 2) ** 2 / logarithm
                )
                / (8.0 * viscosity)
            )
            if conductance <= 0:
                raise ValidationError(
                    "annulus conductance is non-positive for supplied geometry", segment=label
                )
            gradient = flow_rate / conductance
            friction_method = "EXACT_CONCENTRIC_ANNULUS_POISEUILLE_NEWTONIAN_LAMINAR"
        else:
            reynolds = None
            gradient = _solve_gradient(
                flow_rate,
                lambda trial: _flow_in_annulus_for_gradient(trial, inner / 2.0, outer / 2.0, fluid),
                label=label,
            )
            friction_method = f"CONSTITUTIVE_NUMERICAL_CONCENTRIC_ANNULUS_LAMINAR_{model}"
            assumptions.append(
                "Concentric annulus only; eccentricity, rotation and transition are not modeled."
            )
            assumptions.append(
                "Flow transition is not screened with a qualified generalized Reynolds correlation."
            )
        regime = (
            "LAMINAR_NEWTONIAN_SCREENED"
            if reynolds is not None
            else "LAMINAR_EQUATIONS_ASSUMED_TRANSITION_UNCHECKED"
        )
    else:
        raise ValidationError(
            "hydraulic segment kind must be PIPE or ANNULUS", segment=label, kind=kind
        )
    return SegmentHydraulics(
        sequence=sequence,
        kind=kind,
        label=label,
        length_m=length,
        flow_area_m2=area,
        average_velocity_m_s=velocity,
        reynolds_number=reynolds,
        flow_regime=regime,
        friction_gradient_pa_m=gradient,
        friction_pressure_drop_pa=gradient * length,
        friction_method=friction_method,
        assumptions=tuple(assumptions),
    )


def calculate_hydraulics(
    *,
    flow_rate_m3_s: Any,
    fluid: HydraulicFluid,
    segments: Sequence[Mapping[str, Any]],
    bottom_tvd_m: Any,
    bit_nozzles_mm: Sequence[Any],
    nozzle_discharge_coefficient: Any,
    surface_pressure_loss_pa: Any = None,
    pump_max_pressure_pa: Any = None,
    pump_max_flow_m3_s: Any = None,
) -> HydraulicsResult:
    """Run one explicit steady laminar case and return a reconciled pressure balance."""
    flow = _positive(flow_rate_m3_s, "flow rate")
    density = _positive(fluid.density_kg_m3, "mud density")
    tvd = _positive(bottom_tvd_m, "bottom TVD")
    if not segments:
        raise ValidationError("at least one explicit pipe or annular flow segment is required")
    model = fluid.model.upper()
    if model not in {"NEWTONIAN", "BINGHAM_PLASTIC", "POWER_LAW", "HERSCHEL_BULKLEY"}:
        raise ValidationError("unsupported hydraulic rheology model", model=fluid.model)
    results = tuple(
        _segment_result(index, segment, flow_rate=flow, fluid=fluid)
        for index, segment in enumerate(segments, start=1)
    )
    pipe_loss = sum(row.friction_pressure_drop_pa for row in results if row.kind == "PIPE")
    annular_loss = sum(row.friction_pressure_drop_pa for row in results if row.kind == "ANNULUS")
    if not any(row.kind == "ANNULUS" for row in results):
        raise ValidationError(
            "at least one annular segment is required for annular pressure and ECD"
        )

    diameters = [
        _positive(item, f"nozzle {index} diameter") / 1000.0
        for index, item in enumerate(bit_nozzles_mm, 1)
    ]
    if not diameters:
        raise ValidationError(
            "explicit bit nozzle diameters are required; total flow area is not guessed"
        )
    coefficient = _positive(nozzle_discharge_coefficient, "explicit nozzle discharge coefficient")
    if coefficient > 1.0:
        raise ValidationError("nozzle discharge coefficient must not exceed 1.0", value=coefficient)
    total_area = sum(math.pi * diameter**2 / 4.0 for diameter in diameters)
    nozzle_velocity = flow / total_area
    bit_loss = density * nozzle_velocity**2 / (2.0 * coefficient**2)
    surface_loss = (
        None
        if surface_pressure_loss_pa is None
        else _positive(
            surface_pressure_loss_pa, "stated surface-system pressure loss", allow_zero=True
        )
    )
    downhole_subtotal = pipe_loss + annular_loss + bit_loss
    system_total = None if surface_loss is None else downhole_subtotal + surface_loss
    ecd_kg_m3 = density + annular_loss / (_GRAVITY_M_S2 * tvd)
    ecd_ppg = ecd_kg_m3 * _PPG_PER_KG_M3
    bit_power_kw = bit_loss * flow / 1000.0
    total_power_kw = (
        (system_total if system_total is not None else downhole_subtotal) * flow / 1000.0
    )

    max_pressure = (
        None
        if pump_max_pressure_pa is None
        else _positive(pump_max_pressure_pa, "pump pressure limit", allow_zero=True)
    )
    max_flow = (
        None
        if pump_max_flow_m3_s is None
        else _positive(pump_max_flow_m3_s, "pump flow limit", allow_zero=True)
    )
    pressure_for_limit = system_total if system_total is not None else downhole_subtotal
    pressure_status = (
        "LIMIT_NOT_STATED"
        if max_pressure is None
        else "INCOMPLETE_SURFACE_LOSS_EXCLUDED"
        if surface_loss is None
        else "OVER_STATED_LIMIT"
        if pressure_for_limit > max_pressure
        else "WITHIN_STATED_LIMIT"
    )
    flow_status = (
        "LIMIT_NOT_STATED"
        if max_flow is None
        else "OVER_STATED_LIMIT"
        if flow > max_flow
        else "WITHIN_STATED_LIMIT"
    )
    warnings = [
        "EXECUTABLE_NOT_QUALIFIED: hydraulic correlation scope is fully developed laminar flow only.",
        "No turbulent correlation, transient/surge-swab, rotation, cuttings transport, or eccentric annulus model is implemented.",
        "Non-Newtonian transition screening is not implemented; the numeric solution is conditional on laminar flow.",
        "Pressure subtotal includes pipe, annulus and bit only; surface loss is excluded unless explicitly supplied.",
        "No pump efficiency, safety margin, or manufacturer operating envelope is inferred.",
    ]
    if surface_loss is None:
        warnings.append(
            "Surface-system pressure losses are unknown; the system total is not reported."
        )
    if model != "NEWTONIAN":
        warnings.append(
            "The selected rheology fit remains unqualified and is not extrapolated beyond its measured range by this engine."
        )
    if pressure_status == "OVER_STATED_LIMIT" or flow_status == "OVER_STATED_LIMIT":
        warnings.append(
            "The calculated operating point exceeds a declared pump limit; no operational recommendation is made."
        )
    assumptions = (
        "Steady incompressible, single-phase, fully developed laminar flow; no slip at wetted walls.",
        "Pipe and concentric annulus cross-sections are independently solved from the selected constitutive relation.",
        "The only bit loss is an explicit ideal-orifice estimate with the user-supplied discharge coefficient.",
        "ECD uses the sum of annular friction pressure losses divided by the explicitly supplied bottom TVD; pipe and bit losses are excluded.",
        "Hydraulic power is pressure drop multiplied by flow rate; pump efficiency is not included.",
    )
    return HydraulicsResult(
        method_id=HYDRAULICS_METHOD_ID,
        method_version=HYDRAULICS_METHOD_VERSION,
        rheology_model=model,
        flow_rate_m3_s=flow,
        density_kg_m3=density,
        segments=results,
        pipe_friction_pressure_pa=pipe_loss,
        annular_friction_pressure_pa=annular_loss,
        bit_nozzle_pressure_drop_pa=bit_loss,
        stated_surface_pressure_loss_pa=surface_loss,
        downhole_pressure_subtotal_pa=downhole_subtotal,
        total_system_pressure_pa=system_total,
        annular_velocity_by_segment_m_s=tuple(
            row.average_velocity_m_s for row in results if row.kind == "ANNULUS"
        ),
        bottom_tvd_m=tvd,
        bottom_e_c_d_kg_m3=ecd_kg_m3,
        bottom_e_c_d_ppg=ecd_ppg,
        nozzle_total_flow_area_m2=total_area,
        nozzle_exit_velocity_m_s=nozzle_velocity,
        bit_hydraulic_power_kw=bit_power_kw,
        total_hydraulic_power_kw=total_power_kw,
        pump_pressure_limit_status=pressure_status,
        pump_flow_limit_status=flow_status,
        execution_status="EXECUTED",
        input_validation_status="PASS",
        qualification_status="NOT_QUALIFIED",
        approval_status="NOT_REQUESTED",
        field_use_authorization="NOT_AUTHORIZED",
        assumptions=assumptions,
        warnings=tuple(warnings),
    )
