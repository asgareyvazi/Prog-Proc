"""Real offscreen Qt test for the persisted Mud Program/rheology/hydraulics UI."""

from __future__ import annotations

import json

from drilling_intelligence.engineering.design_service import EngineeringDesignService
from drilling_intelligence.wells.repository import WellRepository


def test_engineering_page_runs_persisted_workflows_and_reopens_history(qt_app, workspace) -> None:
    with workspace.database.unit_of_work() as session:
        well = WellRepository(session).create_well("QT-ENGINEERING-01")
        section = WellRepository(session).get_or_create_section(well, "12-1/4 in", sequence=1)
        well_id, section_id = well.id, section.id

    from drilling_intelligence.ui.engineering_design_page import EngineeringDesignPage

    page = EngineeringDesignPage(lambda: workspace)
    index = page.well_combo.findData(well_id)
    page.well_combo.setCurrentIndex(index)
    page.section_combo.setCurrentIndex(page.section_combo.findData(section_id))
    qt_app.processEvents()

    page.program_title.setText("Synthetic UI design")
    page.program_basis.setPlainText("Synthetic test inputs only; not a field recommendation.")
    page.program_source.setText("SYN-QT-MUD-001 page 1")
    page.program_author.setText("declared-qt-author")
    page.program_properties.setPlainText(
        json.dumps(
            [
                {"property_key": "mud_density", "target_value": 1000, "unit": "kg/m3"},
                {"property_key": "dynamic_viscosity", "target_value": 20, "unit": "cP"},
            ]
        )
    )
    page.program_assumptions.setPlainText('["Synthetic UI test only."]')
    page.program_create.click()
    qt_app.processEvents()
    assert "Created Mud Program revision 1" in page.status_label.text()
    service = EngineeringDesignService.for_workspace(workspace)
    programs = service.list_mud_programs(well_id=well_id, section_id=section_id)
    assert len(programs) == 1
    program = programs[0]
    assert page.hyd_program.currentData() == program.id

    page.rheo_sample.setText("QT-SAMPLE-001")
    page.rheo_model.setText("Declared six-speed instrument")
    page.rheo_source.setText("SYN-QT-RHEO-001 page 2")
    page.rheo_author.setText("declared-qt-recorder")
    page.rheo_readings.setPlainText(
        json.dumps({"600": 80, "300": 55, "200": 43, "100": 31, "60": 25, "30": 19})
    )
    page.rheo_save.click()
    qt_app.processEvents()
    assert "qualification NOT_QUALIFIED" in page.status_label.text()
    tests = service.list_rheology_tests(well_id=well_id, section_id=section_id)
    assert len(tests) == 1
    assert tests[0].review_status == "UNREVIEWED"

    page.hyd_title.setText("Synthetic UI laminar case")
    page.hyd_flow.setText("0.1")
    page.hyd_model.setCurrentText("NEWTONIAN")
    page.hyd_viscosity.setText("20")
    page.hyd_tvd.setText("1000")
    page.hyd_segments.setPlainText(
        json.dumps(
            [
                {
                    "kind": "PIPE",
                    "label": "test pipe",
                    "length": 1000,
                    "length_unit": "m",
                    "pipe_internal_diameter": 0.1,
                    "diameter_unit": "m",
                    "source_reference": "SYN-QT-GEOM-001 pipe",
                },
                {
                    "kind": "ANNULUS",
                    "label": "test annulus",
                    "length": 1000,
                    "length_unit": "m",
                    "annulus_inner_diameter": 0.1,
                    "annulus_outer_diameter": 0.2,
                    "diameter_unit": "m",
                    "source_reference": "SYN-QT-GEOM-001 annulus",
                },
            ]
        )
    )
    page.hyd_nozzles.setText("[10]")
    page.hyd_cd.setText("0.9")
    page.hyd_source.setText("SYN-QT-HYD-001")
    page.hyd_author.setText("declared-qt-hydraulic-author")
    page.hyd_run.click()
    qt_app.processEvents()
    assert "system total incomplete (surface loss not supplied)" in page.status_label.text()
    cases = service.list_hydraulic_cases(well_id=well_id, section_id=section_id)
    assert len(cases) == 1
    assert cases[0].mud_program_revision_id == program.id
    assert cases[0].outputs["total_system_pressure_pa"] is None
    assert cases[0].execution_status == "EXECUTED"
    assert cases[0].qualification_status == "NOT_QUALIFIED"

    page.tabs.setCurrentIndex(3)
    qt_app.processEvents()
    assert page.history_table.rowCount() == 3
    page.history_table.selectRow(2)
    qt_app.processEvents()
    assert "Hydraulic case" in page.detail_view.toPlainText()
    assert cases[0].id in page.detail_view.toPlainText()
    page.close()
    page.deleteLater()
    qt_app.processEvents()
