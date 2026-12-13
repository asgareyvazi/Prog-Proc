"""Numerical contract for the two-point Bingham rheology method."""

from __future__ import annotations

import pytest

from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.engineering.mud_rheology import (
    MUD_BINGHAM_METHOD_ID,
    MUD_BINGHAM_METHOD_VERSION,
    bingham_from_600_300,
)


def test_bingham_two_point_reference_vector_and_explicit_limits() -> None:
    result = bingham_from_600_300(80, 55)
    assert result.method_id == MUD_BINGHAM_METHOD_ID
    assert result.method_version == MUD_BINGHAM_METHOD_VERSION
    assert result.plastic_viscosity_cp == 25
    assert result.yield_point_lb_per_100ft2 == 30
    assert result.qualification_status == "NOT_QUALIFIED"
    assert any("cannot assess" in warning for warning in result.warnings)


@pytest.mark.parametrize(
    ("theta_600", "theta_300", "message"),
    [
        ("bad", 20, "finite numeric"),
        (float("nan"), 20, "finite numeric"),
        (20, -1, "cannot be negative"),
        (40, 50, "at least the 300 rpm"),
        (100, 40, "negative Bingham yield point"),
    ],
)
def test_bingham_refuses_invalid_readings(theta_600, theta_300, message) -> None:
    with pytest.raises(ValidationError, match=message):
        bingham_from_600_300(theta_600, theta_300)
