"""Narrow mud-rheology calculation primitives with explicit limitations.

This first executable slice derives Bingham-plastic PV/YP from 600/300 rpm readings
from a six-speed rotational viscometer. It does not fit a model, infer readings, make
treatment recommendations, or qualify a mud design for field use.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

from ..core.errors import ValidationError

MUD_BINGHAM_METHOD_ID = "mud.rheology.bingham_600_300"
MUD_BINGHAM_METHOD_VERSION = "1"


@dataclass(frozen=True)
class BinghamRheologyResult:
    method_id: str
    method_version: str
    theta_600: float
    theta_300: float
    plastic_viscosity_cp: float
    yield_point_lb_per_100ft2: float
    model: str
    assumptions: tuple[str, ...]
    warnings: tuple[str, ...]
    execution_status: str = "EXECUTED"
    input_validation_status: str = "PASS"
    qualification_status: str = "NOT_QUALIFIED"
    approval_status: str = "NOT_REQUESTED"
    field_use_authorization: str = "NOT_AUTHORIZED"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _finite_reading(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValidationError(f"{label} must be a finite numeric dial reading") from exc
    if not math.isfinite(number):
        raise ValidationError(f"{label} must be a finite numeric dial reading")
    if number < 0:
        raise ValidationError(f"{label} cannot be negative", value=number)
    return number


def bingham_from_600_300(theta_600: Any, theta_300: Any) -> BinghamRheologyResult:
    """Derive PV and YP from an explicitly stated 600/300 rpm viscometer pair.

    For standard dial readings in lb/100 ft²:
      PV [cP] = theta_600 - theta_300
      YP [lb/100 ft²] = theta_300 - PV

    The two points determine these two Bingham parameters exactly; they cannot test
    whether the Bingham model describes the fluid curve. Instrument calibration and
    the source of the readings are also outside this pure calculation.
    """
    r600 = _finite_reading(theta_600, "600 rpm reading")
    r300 = _finite_reading(theta_300, "300 rpm reading")
    if r600 < r300:
        raise ValidationError(
            "600 rpm reading must be at least the 300 rpm reading for this calculation",
            theta_600=r600,
            theta_300=r300,
        )
    pv = r600 - r300
    yp = r300 - pv
    if yp < 0:
        raise ValidationError(
            "the two readings imply a negative Bingham yield point; review the source data and model applicability",
            theta_600=r600,
            theta_300=r300,
            derived_yield_point=yp,
        )
    return BinghamRheologyResult(
        method_id=MUD_BINGHAM_METHOD_ID,
        method_version=MUD_BINGHAM_METHOD_VERSION,
        theta_600=r600,
        theta_300=r300,
        plastic_viscosity_cp=pv,
        yield_point_lb_per_100ft2=yp,
        model="BINGHAM_PLASTIC_TWO_POINT_600_300_RPM",
        assumptions=(
            "Readings are dial readings from a six-speed rotational viscometer at exactly 600 and 300 rpm.",
            "Dial reading scale is lb/100 ft^2; PV output is cP under the stated standard convention.",
            "No instrument correction, temperature correction, curve fit, or model-adequacy test is applied.",
        ),
        warnings=(
            "EXECUTABLE_NOT_QUALIFIED: source readings and instrument calibration are not independently verified.",
            "Two data points determine PV/YP but cannot assess whether Bingham Plastic represents the full rheology curve.",
            "Not a treatment recommendation, hydraulics input approval, or field-design qualification.",
        ),
    )
