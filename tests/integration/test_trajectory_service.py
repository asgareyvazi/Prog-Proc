"""Database-backed trajectory persistence and source-lineage contract tests."""

from __future__ import annotations

import pytest
from tests.fixtures.fieldops import ingest_v4, promote_file

from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.engineering.service import EngineeringService
from drilling_intelligence.operations.service import OperationalService

SURVEY_FILE = "directional_survey_well-a3.csv"


def _promoted_stations(workspace) -> tuple[str, list[dict[str, object]]]:
    ingest_v4(workspace)
    promote_file(workspace, SURVEY_FILE)
    operations = OperationalService.for_workspace(workspace)
    runs = operations.list_survey_runs(limit=100)
    assert len(runs) == 1
    run = runs[0]
    stations = operations.list_survey_stations(survey_run_id=run.id, limit=5000)
    stations.sort(key=lambda station: station.sequence)
    return str(run.id), [
        {
            "md": float(station.md_value),
            "inclination_deg": float(station.inclination_value),
            "azimuth_deg": float(station.azimuth_value),
            "md_unit": str(station.md_unit),
            "station_id": str(station.id),
            "survey_run_id": str(run.id),
            "source_reference": f"survey_run:{run.id}/station:{station.id}",
        }
        for station in stations
    ]


def test_trajectory_persistence_retains_survey_run_and_station_lineage(workspace) -> None:
    run_id, stations = _promoted_stations(workspace)
    assert len(stations) == 5
    run = OperationalService.for_workspace(workspace).list_survey_runs(limit=100)[0]

    calculation, created = EngineeringService.for_workspace(
        workspace
    ).record_trajectory_calculation(
        well_id=str(run.well_id),
        survey_run_id=run_id,
        stations=stations,
        north_reference="grid",
        datum="declared test datum",
        created_by="trajectory-lineage-test",
    )
    assert created
    assert calculation.inputs["survey_run_id"] == run_id
    assert len(calculation.inputs["stations"]) == len(stations)
    assert all(item["survey_run_id"] == run_id for item in calculation.inputs["stations"])
    assert all(item["survey_station_id"] for item in calculation.inputs["stations"])
    assert all(item["source_original"]["md"] is not None for item in calculation.inputs["stations"])
    assert calculation.validation["qualification_status"] == "NOT_QUALIFIED"
    assert any(
        "review status is CANDIDATE" in warning
        for warning in calculation.validation["source_warnings"]
    )
    assert any(
        item["kind"] == "survey_station" and item["survey_run_id"] == run_id
        for item in calculation.provenance
    )

    from drilling_intelligence.engineering.repository import EngineeringRepository

    with workspace.database.read_only() as session:
        reopened = EngineeringRepository(session).get_calculation(calculation.id)
    assert reopened.inputs == calculation.inputs
    assert reopened.outputs == calculation.outputs
    assert reopened.provenance == calculation.provenance


def test_trajectory_service_retains_edits_and_mixed_manual_station_lineage(workspace) -> None:
    run_id, stations = _promoted_stations(workspace)
    run = OperationalService.for_workspace(workspace).list_survey_runs(limit=100)[0]
    stations[0]["inclination_deg"] = float(stations[0]["inclination_deg"]) + 0.1
    stations.append(
        {
            "md": 10200.0,
            "inclination_deg": 9.0,
            "azimuth_deg": 143.0,
            "md_unit": "ft",
            "source_reference": "ui-added-station",
        }
    )

    calculation, created = EngineeringService.for_workspace(
        workspace
    ).record_trajectory_calculation(
        well_id=str(run.well_id),
        survey_run_id=run_id,
        stations=stations,
        north_reference="grid",
        created_by="trajectory-edit-test",
    )
    assert created
    assert calculation.inputs["stations"][0]["input_differs_from_source"] is True
    assert calculation.inputs["stations"][0]["source_original"]["inclination_deg"] == 1.2
    assert calculation.inputs["stations"][-1]["survey_station_id"] is None
    assert calculation.inputs["stations"][-1]["survey_run_id"] is None
    assert any(
        "1 station(s) not attached" in warning
        for warning in calculation.validation["source_warnings"]
    )
    assert any(
        item["kind"] == "survey_station" and item.get("input_differs_from_source")
        for item in calculation.provenance
    )
    assert any(item["kind"] == "survey_input" for item in calculation.provenance)


def test_trajectory_service_refuses_inconsistent_run_provenance(workspace) -> None:
    run_id, stations = _promoted_stations(workspace)
    run = OperationalService.for_workspace(workspace).list_survey_runs(limit=100)[0]
    stations[0]["survey_run_id"] = "different-run"
    with pytest.raises(ValidationError, match="different SurveyRun"):
        EngineeringService.for_workspace(workspace).record_trajectory_calculation(
            well_id=str(run.well_id),
            survey_run_id=run_id,
            stations=stations,
            created_by="trajectory-lineage-test",
        )


def test_trajectory_service_refuses_a_station_id_outside_selected_survey_run(workspace) -> None:
    run_id, stations = _promoted_stations(workspace)
    run = OperationalService.for_workspace(workspace).list_survey_runs(limit=100)[0]
    stations[0]["station_id"] = "not-a-member-of-this-survey-run"
    with pytest.raises(ValidationError, match="not members of the selected SurveyRun"):
        EngineeringService.for_workspace(workspace).record_trajectory_calculation(
            well_id=str(run.well_id),
            survey_run_id=run_id,
            stations=stations,
            created_by="trajectory-lineage-test",
        )
