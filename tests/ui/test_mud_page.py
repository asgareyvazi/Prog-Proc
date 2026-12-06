"""Offscreen workflow check for persisted and reopened Mud rheology results."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.ui


def test_mud_rheology_page_calculates_persists_and_reopens(qt_app, workspace) -> None:
    from drilling_intelligence.engineering.repository import EngineeringRepository
    from drilling_intelligence.ui.mud_page import MudEngineeringPage
    from drilling_intelligence.wells.repository import WellRepository

    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well("MUD-RHEOLOGY-UI")
        section = WellRepository(session).get_or_create_section(well, "12-1/4 in", sequence=1)
        well_id, section_id = well.id, section.id

    page = MudEngineeringPage(lambda: workspace)
    try:
        page.well_combo.setCurrentIndex(page.well_combo.findData(well_id))
        page.section_combo.setCurrentIndex(page.section_combo.findData(section_id))
        page.viscometer_input.setText("Synthetic six-speed instrument")
        page.sample_input.setText("UI-SAMPLE-01")
        page.theta600_input.setText("80")
        page.theta300_input.setText("55")
        page.source600_input.setText("SYN-UI-MUD-01, 600 rpm")
        page.locator600_input.setText('{"page": 2, "row": 4}')
        page.source300_input.setText("SYN-UI-MUD-01, 300 rpm")
        page.locator300_input.setText('{"page": 2, "row": 5}')
        page.actor_input.setText("synthetic-ui-recorder")
        page.calculate_button.click()

        assert "PV=25.0 cP" in page.status_label.text()
        assert "NOT_QUALIFIED" in page.status_label.text()
        assert page.history_table.rowCount() == 1
        assert "SYN-UI-MUD-01" in page.result_view.toPlainText()
        assert "plastic_viscosity" in page.result_view.toPlainText()
        with workspace.database.read_only() as session:
            records = EngineeringRepository(session).calculations_for(well_id=well_id, limit=20)
            calculation = next(
                row for row in records if row.method_id == "mud.rheology.bingham_600_300"
            )
        assert calculation.section_id == section_id
        assert calculation.outputs["yield_point"]["value"] == 30.0
        assert calculation.validation["qualification_status"] == "NOT_QUALIFIED"

        page.history_table.clearSelection()
        page.history_table.selectRow(0)
        page.open_selected()
        assert calculation.id in page.result_view.toPlainText()
        assert "source_reference" in page.result_view.toPlainText()
    finally:
        page.close()
        page.deleteLater()
