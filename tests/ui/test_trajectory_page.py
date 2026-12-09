"""Offscreen acceptance checks for persisted trajectory workbench behavior."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.ui


def test_trajectory_page_runs_saves_and_reopens_exact_calculation(qt_app, workspace) -> None:
    from drilling_intelligence.engineering.repository import EngineeringRepository
    from drilling_intelligence.ui.trajectory_page import TrajectoryPage
    from drilling_intelligence.wells.repository import WellRepository

    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well(name="TRAJECTORY-UI-01")
        well_id = well.id

    page = TrajectoryPage(lambda: workspace)
    try:
        page._well_id = well_id
        page.md_unit_combo.setCurrentText("m")
        page._stations = [
            {"md": 0.0, "inclination_deg": 0.0, "azimuth_deg": 0.0, "md_unit": "m"},
            {"md": 1000.0, "inclination_deg": 30.0, "azimuth_deg": 90.0, "md_unit": "m"},
        ]
        page._reload_station_table()
        page.actor_input.setText("trajectory-ui-reviewer")
        page.confirm_check.setChecked(True)
        page._run()
        assert "Persisted survey.minimum_curvature" in page.status_label.text()
        assert page.result_table.rowCount() == 2

        with workspace.database.read_only() as session:
            repository = EngineeringRepository(session)
            saved = repository.calculations_for(well_id=well_id, limit=20)
            calculation = next(
                item for item in saved if item.method_id == "survey.minimum_curvature"
            )
            reopened = repository.get_calculation(calculation.id)
        assert calculation.validation["qualification_status"] == "NOT_QUALIFIED"
        assert calculation.outputs["coordinate_mode"] == "RELATIVE"
        assert len(calculation.inputs["stations"]) == 2
        assert reopened.outputs == calculation.outputs

        index = page.history_combo.findData(calculation.id)
        assert index >= 0
        page.history_combo.setCurrentIndex(index)
        page._load_saved_calculation()
        assert "Opened persisted trajectory" in page.status_label.text()
        assert page.result_table.rowCount() == 2
        assert "Source lineage" in page.result_lineage_label.text()
        assert page._read_station_table()[1]["md"] == 1000.0
    finally:
        page.close()
        page.deleteLater()
