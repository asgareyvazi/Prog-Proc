"""Persisted Mud Program, source-aware rheology, and exact-link hydraulics workflows."""

from __future__ import annotations

import pytest

from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.database.models import (
    Calculation,
    HydraulicCase,
    HydraulicCaseSegment,
    MudRheologyReading,
)
from drilling_intelligence.engineering.design_service import EngineeringDesignService
from drilling_intelligence.wells.repository import WellRepository


def _scope(workspace, name: str) -> tuple[str, str]:
    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well(name)
        section = WellRepository(session).get_or_create_section(well, "12-1/4 in", sequence=1)
        return well.id, section.id


def _program(service, well_id: str, section_id: str):
    return service.create_mud_program(
        well_id=well_id,
        section_id=section_id,
        title="Synthetic WBM design",
        mud_system="WATER_BASED",
        design_basis="Synthetic test input only; not a field recommendation.",
        source_reference="SYN-MUD-DESIGN-001 page 1",
        created_by="declared-program-author",
        properties=[
            {
                "property_key": "mud_density",
                "minimum_value": 9.5,
                "target_value": 10,
                "maximum_value": 10.5,
                "unit": "ppg",
            },
            {"property_key": "dynamic_viscosity", "target_value": 20, "unit": "cP"},
        ],
        assumptions=["Synthetic integration fixture."],
    )


def _segments():
    return [
        {
            "kind": "PIPE",
            "label": "synthetic string bore",
            "length": 1000,
            "length_unit": "m",
            "pipe_internal_diameter": 0.1,
            "diameter_unit": "m",
            "source_reference": "SYN-GEOM-001 pipe ID",
        },
        {
            "kind": "ANNULUS",
            "label": "synthetic concentric annulus",
            "length": 1000,
            "length_unit": "m",
            "annulus_inner_diameter": 0.1,
            "annulus_outer_diameter": 0.2,
            "diameter_unit": "m",
            "source_reference": "SYN-GEOM-001 annular dimensions",
        },
    ]


def _newtonian_case(service, well_id, section_id, program_id, *, flow=1.0, revise=""):
    return service.calculate_hydraulic_case(
        well_id=well_id,
        section_id=section_id,
        title="Synthetic laminar hydraulics",
        mud_program_revision_id=program_id,
        revise_case_id=revise,
        flow_rate=flow,
        flow_rate_unit="L/s",
        rheology_model="NEWTONIAN",
        dynamic_viscosity=20,
        dynamic_viscosity_unit="cP",
        bottom_tvd=1000,
        depth_unit="m",
        segments=_segments(),
        bit_nozzles_mm=[12.7, 12.7, 12.7],
        nozzle_discharge_coefficient=0.9,
        surface_pressure_loss=0,
        pressure_unit="psi",
        pump_max_pressure=10000,
        pump_max_flow=20,
        pump_max_flow_unit="L/s",
        source_reference="SYN-HYDRAULIC-INPUTS-001",
        created_by="declared-hydraulic-author",
    )


def test_mud_program_targets_revision_and_declared_review_are_persisted(workspace) -> None:
    well_id, section_id = _scope(workspace, "MUD-PROGRAM-01")
    service = EngineeringDesignService.for_workspace(workspace)
    first = _program(service, well_id, section_id)
    assert first.revision == 1 and first.review_status == "DRAFT"
    targets = service.properties_for_program(first.id)
    density = next(row for row in targets if row.property_key == "mud_density")
    assert (density.minimum_value, density.target_value, density.maximum_value) == (9.5, 10, 10.5)
    assert density.source_state == "UNVERIFIED_DECLARATION"
    service.review_mud_program(
        first.id,
        decision="TECHNICALLY_REVIEWED",
        actor="declared-reviewer",
        note="synthetic review",
    )
    service.review_mud_program(
        first.id, decision="APPROVED", actor="declared-approver", note="synthetic approval only"
    )
    second = service.revise_mud_program(
        first.id,
        created_by="declared-revision-author",
        design_basis="Explicit synthetic target revision.",
        properties=[
            {
                "property_key": "mud_density",
                "minimum_value": 9.7,
                "target_value": 10.2,
                "maximum_value": 10.7,
                "unit": "ppg",
            },
            {"property_key": "dynamic_viscosity", "target_value": 22, "unit": "cP"},
        ],
    )
    rows = service.list_mud_programs(well_id=well_id, section_id=section_id)
    assert next(row for row in rows if row.id == first.id).is_current is False
    assert (
        second.revision == 2
        and second.supersedes_id == first.id
        and second.review_status == "DRAFT"
    )


def test_source_aware_multispeed_sample_fit_and_review_are_distinct(workspace) -> None:
    well_id, section_id = _scope(workspace, "RHEOLOGY-01")
    service = EngineeringDesignService.for_workspace(workspace)
    program = _program(service, well_id, section_id)
    test = service.save_rheology_test(
        well_id=well_id,
        section_id=section_id,
        mud_program_revision_id=program.id,
        sample_id="SYN-SAMPLE-001",
        sample_kind="FIELD",
        readings={600: 80, 300: 55, 200: 43, 100: 31, 60: 25, 30: 19},
        measured_at_text="2026-10-20T10:00:00+00:00",
        measured_md=1200,
        measured_md_unit="m",
        instrument_model="Synthetic Fann-type instrument",
        instrument_geometry="FANN_R1_B1",
        calibration_reference="SYN-CAL-001",
        source_reference="SYN-RHEOLOGY-LOG-001 page 2",
        source_locator={"page": 2, "row": 8},
        source_excerpt="Synthetic readings.",
        created_by="declared-field-recorder",
    )
    assert test.source_state == "UNVERIFIED_DECLARATION"
    with workspace.database.read_only() as session:
        assert len(session.query(MudRheologyReading).filter_by(test_id=test.id).all()) == 6
    service.review_rheology_test(
        test.id, decision="VALUE_ACCEPTED", actor="declared-value-reviewer"
    )
    calculation, fit, created = service.calculate_rheology(
        test.id, model="BINGHAM_PLASTIC", created_by="declared-fit-recorder"
    )
    assert created and fit.method_id == "mud.rheology.bingham_multipoint"
    assert calculation.validation["execution_status"] == "EXECUTED"
    assert calculation.validation["measurement_review_status"] == "VALUE_ACCEPTED"
    assert calculation.validation["qualification_status"] == "NOT_QUALIFIED"
    assert calculation.validation["field_use_authorization"] == "NOT_AUTHORIZED"
    assert calculation.inputs["mud_rheology_test_id"] == test.id
    with pytest.raises(ValidationError, match="one-shot"):
        service.review_rheology_test(
            test.id, decision="REVIEW_REQUIRED", actor="another-declared-reviewer"
        )


def test_newtonian_hydraulic_case_persists_exact_inputs_revision_and_reopen(workspace) -> None:
    well_id, section_id = _scope(workspace, "HYDRAULICS-01")
    service = EngineeringDesignService.for_workspace(workspace)
    program = _program(service, well_id, section_id)
    case, result, created = _newtonian_case(service, well_id, section_id, program.id)
    assert created and case.mud_program_revision_id == program.id
    assert case.dynamic_viscosity_pa_s == 0.02
    assert case.execution_status == "EXECUTED" and case.qualification_status == "NOT_QUALIFIED"
    assert result.total_system_pressure_pa is not None and result.annular_friction_pressure_pa > 0
    assert result.bottom_e_c_d_kg_m3 > result.density_kg_m3
    with workspace.database.read_only() as session:
        calculation = session.get(Calculation, case.calculation_id)
        stored = session.get(HydraulicCase, case.id)
        segments = list(
            session.query(HydraulicCaseSegment)
            .filter_by(hydraulic_case_id=case.id)
            .order_by(HydraulicCaseSegment.sequence)
            .all()
        )
    assert calculation.validation["qualification_status"] == "NOT_QUALIFIED"
    assert calculation.inputs["mud_program_revision_id"] == program.id
    assert stored is not None and len(segments) == 2
    revised, changed, _ = _newtonian_case(
        service, well_id, section_id, program.id, flow=0.8, revise=case.id
    )
    rows = service.list_hydraulic_cases(well_id=well_id, section_id=section_id)
    assert next(row for row in rows if row.id == case.id).is_current is False
    assert (
        revised.revision == 2
        and revised.supersedes_id == case.id
        and changed.flow_rate_m3_s == 0.0008
    )


def test_exact_multispeed_rheology_calculation_flows_into_hydraulic_case(workspace) -> None:
    well_id, section_id = _scope(workspace, "HYDRAULICS-RHEOLOGY-LINK-01")
    service = EngineeringDesignService.for_workspace(workspace)
    program = _program(service, well_id, section_id)
    test = service.save_rheology_test(
        well_id=well_id,
        section_id=section_id,
        mud_program_revision_id=program.id,
        sample_id="LINKED-SAMPLE-001",
        sample_kind="LAB",
        readings={600: 80, 300: 55, 200: 43, 100: 31, 60: 25, 30: 19},
        instrument_model="Synthetic Fann-type instrument",
        instrument_geometry="FANN_R1_B1",
        source_reference="SYN-LINKED-RHEOLOGY-001",
        created_by="declared-lab-recorder",
    )
    calculation, fit, _created = service.calculate_rheology(
        test.id, model="BINGHAM_PLASTIC", created_by="declared-fit-recorder"
    )
    case, result, created = service.calculate_hydraulic_case(
        well_id=well_id,
        section_id=section_id,
        title="Synthetic exact rheology-linked case",
        mud_program_revision_id=program.id,
        flow_rate=0.5,
        flow_rate_unit="L/s",
        rheology_model="BINGHAM_PLASTIC",
        rheology_calculation_id=calculation.id,
        rheology_test_id=test.id,
        bottom_tvd=1000,
        depth_unit="m",
        segments=_segments(),
        bit_nozzles_mm=[10],
        nozzle_discharge_coefficient=0.9,
        source_reference="SYN-LINKED-HYD-001",
        created_by="declared-hydraulic-author",
    )
    assert fit.qualification_status == "NOT_QUALIFIED"
    assert (
        created
        and case.rheology_calculation_id == calculation.id
        and case.rheology_test_id == test.id
    )
    assert case.mud_program_revision_id == program.id
    assert result.execution_status == "EXECUTED" and result.qualification_status == "NOT_QUALIFIED"
    assert any("not qualified" in warning.lower() for warning in case.warnings)
