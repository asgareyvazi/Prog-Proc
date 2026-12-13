"""Persist/reopen workflow for the source-cited Mud rheology calculation slice."""

from __future__ import annotations

import pytest

from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.engineering.repository import EngineeringRepository
from drilling_intelligence.engineering.service import EngineeringService
from drilling_intelligence.wells.repository import WellRepository


def test_mud_rheology_calculates_persists_and_reopens_exact_scope(workspace) -> None:
    with workspace.database.unit_of_work() as setup:
        well = WellRepository(setup).create_well("MUD-RHEOLOGY-01")
        section = WellRepository(setup).get_or_create_section(well, "12-1/4 in", sequence=2)
        well_id, section_id = well.id, section.id

    service = EngineeringService.for_workspace(workspace)
    with workspace.database.unit_of_work() as active:
        calculation, created = service.record_mud_bingham_rheology(
            well_id=well_id,
            section_id=section_id,
            theta_600=80,
            theta_300=55,
            source_reference_600="SYN-MUD-LOG-01, sample A, 600 rpm",
            source_reference_300="SYN-MUD-LOG-01, sample A, 300 rpm",
            locator_600={"page": 2, "row": 4},
            locator_300={"page": 2, "row": 5},
            sample_id="SAMPLE-A",
            viscometer_model="Synthetic six-speed instrument",
            temperature_value=25,
            temperature_unit="degC",
            created_by="synthetic-operator",
            session=active,
        )
        calculation_id = calculation.id
        assert created is True
        assert calculation.method_id == "mud.rheology.bingham_600_300"
        assert calculation.method_version == "1"
        assert calculation.well_id == well_id
        assert calculation.section_id == section_id
        assert calculation.record_state == "ACTUAL"
        assert calculation.outputs["plastic_viscosity"] == {
            "value": 25.0,
            "unit": "cP",
            "basis": "theta_600_rpm - theta_300_rpm",
        }
        assert calculation.outputs["yield_point"]["value"] == 30.0
        assert calculation.inputs["measurement_temperature"]["used_in_calculation"] is False
        assert calculation.validation["qualification_status"] == "NOT_QUALIFIED"
        assert calculation.provenance[0]["source_verified"] is False
        assert calculation.provenance[0]["locator"] == {"page": 2, "row": 4}

    with workspace.database.unit_of_work() as active:
        repository = EngineeringRepository(active)
        reopened = repository.get_calculation(calculation_id)
        assert reopened.inputs["theta_600_rpm"]["value"] == 80
        assert reopened.outputs["yield_point"]["value"] == 30
        history = repository.calculations_for(well_id=well_id, section_id=section_id)
        assert [row.id for row in history if row.method_id == calculation.method_id] == [
            calculation_id
        ]

    with workspace.database.unit_of_work() as active:
        repeated, created = service.record_mud_bingham_rheology(
            well_id=well_id,
            section_id=section_id,
            theta_600=80,
            theta_300=55,
            source_reference_600="SYN-MUD-LOG-01, sample A, 600 rpm",
            source_reference_300="SYN-MUD-LOG-01, sample A, 300 rpm",
            locator_600={"page": 2, "row": 4},
            locator_300={"page": 2, "row": 5},
            sample_id="SAMPLE-A",
            viscometer_model="Synthetic six-speed instrument",
            temperature_value=25,
            temperature_unit="degC",
            created_by="different-declared-recorder",
            session=active,
        )
        assert repeated.id == calculation_id
        assert created is False


def test_mud_rheology_requires_two_sources_and_matching_well_section(workspace) -> None:
    with workspace.database.unit_of_work() as setup:
        first = WellRepository(setup).create_well("MUD-RHEOLOGY-A")
        second = WellRepository(setup).create_well("MUD-RHEOLOGY-B")
        section = WellRepository(setup).get_or_create_section(second, "8-1/2 in")
        first_id, section_id = first.id, section.id
    service = EngineeringService.for_workspace(workspace)

    with (
        workspace.database.unit_of_work() as active,
        pytest.raises(ValidationError, match="both viscometer readings require source references"),
    ):
        service.record_mud_bingham_rheology(
            well_id=first_id,
            theta_600=80,
            theta_300=55,
            source_reference_600="",
            source_reference_300="",
            viscometer_model="synthetic",
            created_by="declared-test-recorder",
            session=active,
        )

    with (
        workspace.database.unit_of_work() as active,
        pytest.raises(ValidationError, match="does not belong"),
    ):
        service.record_mud_bingham_rheology(
            well_id=first_id,
            section_id=section_id,
            theta_600=80,
            theta_300=55,
            source_reference_600="SRC-600",
            source_reference_300="SRC-300",
            viscometer_model="synthetic",
            created_by="declared-test-recorder",
            session=active,
        )
