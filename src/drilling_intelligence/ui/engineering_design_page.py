"""Interactive source-aware Mud Program, rheology and hydraulics workbench."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy import select

from ..core.errors import DrillingIntelligenceError
from ..database.models import Calculation, HydraulicCaseSegment, MudRheologyReading
from ..engineering.design_service import EngineeringDesignService
from ..wells.repository import WellRepository


def _json_value(text: str, label: str, expected: type) -> Any:
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{label}: invalid JSON at line {exc.lineno}, column {exc.colno}."
        ) from exc
    if not isinstance(value, expected):
        raise TypeError(f"{label} must be a JSON {expected.__name__}.")
    return value


def _row_payload(row: Any) -> dict[str, Any]:
    payload = {
        key: value
        for key, value in vars(row).items()
        if not key.startswith("_") and key not in {"created_at", "updated_at"}
    }
    for key in ("created_at", "updated_at"):
        if hasattr(row, key):
            value = getattr(row, key)
            payload[key] = value.isoformat() if value is not None else None
    return payload


class EngineeringDesignPage(QWidget):
    """An executable GUI over persisted engineering services; declarations stay unverified."""

    def __init__(self, workspace_getter: Callable[[], Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._workspace_getter = workspace_getter
        self._history: dict[tuple[str, str], dict[str, Any]] = {}
        self._build()
        self.refresh_wells()

    def _workspace(self) -> Any:
        workspace = self._workspace_getter()
        if workspace is None:
            raise DrillingIntelligenceError("Open a workspace before using engineering design.")
        return workspace

    def _service(self) -> EngineeringDesignService:
        return EngineeringDesignService.for_workspace(self._workspace())

    @staticmethod
    def _line(placeholder: str = "") -> QLineEdit:
        widget = QLineEdit()
        widget.setPlaceholderText(placeholder)
        return widget

    @staticmethod
    def _text(placeholder: str, initial: str = "") -> QTextEdit:
        widget = QTextEdit()
        widget.setPlaceholderText(placeholder)
        if initial:
            widget.setPlainText(initial)
        return widget

    def _build(self) -> None:
        root = QVBoxLayout(self)
        intro = QLabel(
            "<b>Mud Program & Engineering Design</b> — source-aware, revisioned records and "
            "executable calculations. Recorder/reviewer names are declarations, not authentication. "
            "Computed results remain NOT_QUALIFIED and NOT_AUTHORIZED for field use."
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        scope = QGroupBox("Exact engineering scope")
        scope_form = QFormLayout(scope)
        self.well_combo = QComboBox()
        self.section_combo = QComboBox()
        self.refresh_button = QPushButton("Refresh wells / sections / history")
        self.refresh_button.clicked.connect(self.refresh_wells)
        scope_form.addRow("Well", self.well_combo)
        scope_form.addRow("Hole section", self.section_combo)
        scope_form.addRow(self.refresh_button)
        root.addWidget(scope)
        self.well_combo.currentIndexChanged.connect(self._refresh_sections)
        self.section_combo.currentIndexChanged.connect(self.refresh_history)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._program_tab(), "Mud Program")
        self.tabs.addTab(self._rheology_tab(), "Rheology samples")
        self.tabs.addTab(self._hydraulics_tab(), "Hydraulics")
        self.tabs.addTab(self._history_tab(), "History / reopen / export")
        root.addWidget(self.tabs, 1)
        self.status_label = QLabel("Choose a well and hole section.")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

    def _program_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        form_box = QGroupBox("Create a Mud Program revision")
        form = QFormLayout(form_box)
        self.program_title = self._line("Owner-entered design title")
        self.program_system = QComboBox()
        self.program_system.addItems(["UNSPECIFIED", "WATER_BASED", "NON_AQUEOUS", "OTHER"])
        self.program_basis = self._text("State design intent, scope and limitations.")
        self.program_source = self._line("Required source reference or registered document version")
        self.program_author = self._line("Required declared author; not authenticated")
        self.program_drilling_program_id = self._line("Optional exact Drilling Program revision ID")
        self.program_e_mud_section_id = self._line(
            "Optional exact e_mud section ID from that revision"
        )
        self.program_properties = self._text(
            'JSON array of explicit targets, e.g. [{"property_key":"mud_density","minimum_value":null,"target_value":null,"maximum_value":null,"unit":"ppg"}]'
        )
        self.program_properties.setMaximumHeight(105)
        self.program_assumptions = self._text("Optional JSON array of declared assumptions.", "[]")
        self.program_assumptions.setMaximumHeight(60)
        self.program_create = QPushButton("Create new Mud Program revision")
        self.program_create.clicked.connect(self.create_program)
        self.program_revise = QPushButton("Revise selected Mud Program revision")
        self.program_revise.clicked.connect(self.revise_program)
        self.program_review_actor = self._line("Required declared reviewer; not authenticated")
        self.program_review_decision = QComboBox()
        self.program_review_decision.addItems(
            ["TECHNICALLY_REVIEWED", "APPROVED", "REVIEW_REQUIRED"]
        )
        self.program_review_note = self._line("Review rationale / boundary")
        self.program_review = QPushButton("Record declared review decision")
        self.program_review.clicked.connect(self.review_program)
        buttons = QHBoxLayout()
        buttons.addWidget(self.program_create)
        buttons.addWidget(self.program_revise)
        form.addRow("Title", self.program_title)
        form.addRow("Mud system", self.program_system)
        form.addRow("Design basis", self.program_basis)
        form.addRow("Source reference", self.program_source)
        form.addRow("Declared author", self.program_author)
        form.addRow(
            "Exact Drilling Program revision ID (optional)", self.program_drilling_program_id
        )
        form.addRow("Exact e_mud section ID (optional)", self.program_e_mud_section_id)
        form.addRow("Target properties JSON", self.program_properties)
        form.addRow("Assumptions JSON", self.program_assumptions)
        form.addRow(buttons)
        form.addRow("Declared review attribution (not authentication)", self.program_review_actor)
        form.addRow("Review decision", self.program_review_decision)
        form.addRow("Review note", self.program_review_note)
        form.addRow(self.program_review)
        layout.addWidget(form_box)
        layout.addStretch(1)
        return page

    def _rheology_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        form_box = QGroupBox("Append a raw sample and run a selected, explicitly limited fit")
        form = QFormLayout(form_box)
        self.rheo_program = QComboBox()
        self.rheo_sample = self._line("Declared sample or test ID")
        self.rheo_kind = QComboBox()
        self.rheo_kind.addItems(["FIELD", "LAB", "OTHER"])
        self.rheo_timestamp = self._line("ISO-8601 with timezone, e.g. 2026-10-20T10:00:00+00:00")
        self.rheo_md = self._line("Optional sample measured depth")
        self.rheo_md_unit = QComboBox()
        self.rheo_md_unit.addItems(["m", "ft"])
        self.rheo_model = self._line("Declared instrument manufacturer/model")
        self.rheo_geometry = QComboBox()
        self.rheo_geometry.addItems(["FANN_R1_B1", "DECLARED_OTHER"])
        self.rheo_fit = QComboBox()
        self.rheo_fit.addItems(["BINGHAM_PLASTIC", "NEWTONIAN", "POWER_LAW", "HERSCHEL_BULKLEY"])
        self.rheo_readings = self._text(
            'JSON object of rpm to dial reading; no default values, e.g. {"600":...,"300":...,"200":...,"100":...,"60":...,"30":...}'
        )
        self.rheo_readings.setMaximumHeight(90)
        self.rheo_source = self._line("Required per-sample source reference")
        self.rheo_calibration = self._line("Optional calibration record reference")
        self.rheo_author = self._line("Required declared recorder; not authenticated")
        self.rheo_save = QPushButton("Append raw readings and calculate")
        self.rheo_save.clicked.connect(self.save_rheology)
        self.rheo_review_actor = self._line("Declared reviewer attribution; not authentication")
        self.rheo_review_decision = QComboBox()
        self.rheo_review_decision.addItems(["VALUE_ACCEPTED", "REVIEW_REQUIRED"])
        self.rheo_review_button = QPushButton("Record value-review decision on selected sample")
        self.rheo_review_button.clicked.connect(self.review_rheology)
        for label, widget in (
            ("Exact Mud Program revision (optional)", self.rheo_program),
            ("Sample ID", self.rheo_sample),
            ("Sample kind", self.rheo_kind),
            ("Measured at", self.rheo_timestamp),
            ("Measured MD", self.rheo_md),
            ("MD unit", self.rheo_md_unit),
            ("Instrument model", self.rheo_model),
            ("Instrument geometry", self.rheo_geometry),
            ("Fit model", self.rheo_fit),
            ("Raw readings JSON", self.rheo_readings),
            ("Source reference", self.rheo_source),
            ("Calibration reference", self.rheo_calibration),
            ("Declared recorder", self.rheo_author),
            ("Declared value reviewer", self.rheo_review_actor),
            ("Value-review decision", self.rheo_review_decision),
        ):
            form.addRow(label, widget)
        form.addRow(self.rheo_save)
        form.addRow(self.rheo_review_button)
        layout.addWidget(form_box)
        layout.addWidget(
            QLabel(
                "Unsupported geometry is preserved as raw-only; fitted outputs are explicitly NOT_QUALIFIED."
            )
        )
        layout.addStretch(1)
        return page

    def _hydraulics_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        form_box = QGroupBox("Steady laminar pipe / concentric-annulus case")
        form = QFormLayout(form_box)
        self.hyd_program = QComboBox()
        self.hyd_title = self._line("Case title")
        self.hyd_bha_id = self._line("Optional exact BhaReport ID")
        self.hyd_bit_id = self._line("Optional exact BitRecord ID")
        self.hyd_rheology_calculation_id = self._line(
            "Exact persisted Mud rheology calculation for non-Newtonian case"
        )
        self.hyd_rheology_test_id = self._line("Optional linked raw rheology test ID")
        self.hyd_flow = self._line("Positive owner-entered flow rate")
        self.hyd_flow_unit = QComboBox()
        self.hyd_flow_unit.addItems(["L/s", "m3/s", "gpm"])
        self.hyd_model = QComboBox()
        self.hyd_model.addItems(["NEWTONIAN", "BINGHAM_PLASTIC", "POWER_LAW", "HERSCHEL_BULKLEY"])
        self.hyd_viscosity = self._line("Required for Newtonian; explicit, no inferred conversion")
        self.hyd_viscosity_unit = QComboBox()
        self.hyd_viscosity_unit.addItems(["cP", "Pa.s", "mPa.s"])
        self.hyd_tvd = self._line("Positive bottom TVD")
        self.hyd_depth_unit = QComboBox()
        self.hyd_depth_unit.addItems(["m", "ft"])
        self.hyd_segments = self._text(
            'JSON array; every segment needs explicit geometry, dimensions, length, and source_reference. Example structure: [{"kind":"PIPE","label":"...","length":...,"length_unit":"m","pipe_internal_diameter":...,"diameter_unit":"m","source_reference":"..."},{"kind":"ANNULUS","label":"...","length":...,"length_unit":"m","annulus_inner_diameter":...,"annulus_outer_diameter":...,"diameter_unit":"m","source_reference":"..."}]'
        )
        self.hyd_segments.setMaximumHeight(115)
        self.hyd_nozzles = self._line("JSON array of explicit nozzle diameters in mm")
        self.hyd_cd = self._line("Explicit nozzle discharge coefficient")
        self.hyd_surface_loss = self._line(
            "Optional surface loss; blank means system total incomplete"
        )
        self.hyd_pressure_unit = QComboBox()
        self.hyd_pressure_unit.addItems(["Pa", "kPa", "MPa", "psi"])
        self.hyd_pump_pressure = self._line("Optional stated pump pressure limit")
        self.hyd_pump_flow = self._line("Optional stated pump flow limit")
        self.hyd_pump_flow_unit = QComboBox()
        self.hyd_pump_flow_unit.addItems(["L/s", "m3/s", "gpm"])
        self.hyd_source = self._line("Required source reference for operating and equipment inputs")
        self.hyd_author = self._line("Required declared case author; not authenticated")
        self.hyd_run = QPushButton("Calculate and save hydraulic case")
        self.hyd_run.clicked.connect(self.calculate_hydraulics)
        for label, widget in (
            ("Exact Mud Program revision", self.hyd_program),
            ("Case title", self.hyd_title),
            ("Exact BHA report ID (optional)", self.hyd_bha_id),
            ("Exact bit record ID (optional)", self.hyd_bit_id),
            (
                "Rheology Calculation ID (required for non-Newtonian)",
                self.hyd_rheology_calculation_id,
            ),
            ("Linked raw rheology test ID (optional)", self.hyd_rheology_test_id),
            ("Flow rate", self.hyd_flow),
            ("Flow unit", self.hyd_flow_unit),
            ("Rheology model", self.hyd_model),
            ("Dynamic viscosity", self.hyd_viscosity),
            ("Viscosity unit", self.hyd_viscosity_unit),
            ("Bottom TVD", self.hyd_tvd),
            ("Depth unit", self.hyd_depth_unit),
            ("Segment geometry JSON", self.hyd_segments),
            ("Nozzle diameters mm JSON", self.hyd_nozzles),
            ("Nozzle discharge coefficient", self.hyd_cd),
            ("Optional surface pressure loss", self.hyd_surface_loss),
            ("Pressure unit", self.hyd_pressure_unit),
            ("Optional pump max pressure", self.hyd_pump_pressure),
            ("Optional pump max flow", self.hyd_pump_flow),
            ("Pump flow unit", self.hyd_pump_flow_unit),
            ("Input source reference", self.hyd_source),
            ("Declared author", self.hyd_author),
        ):
            form.addRow(label, widget)
        self.hyd_revise = QPushButton("Save as revision of selected hydraulic case")
        self.hyd_revise.clicked.connect(self.revise_hydraulics)
        buttons = QHBoxLayout()
        buttons.addWidget(self.hyd_run)
        buttons.addWidget(self.hyd_revise)
        form.addRow(buttons)
        layout.addWidget(form_box)
        layout.addWidget(
            QLabel(
                "Implemented scope is steady, fully developed laminar flow; transition, rotation, cuttings, transient, eccentric annulus and field qualification are excluded."
            )
        )
        return page

    def _history_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.history_table = QTableWidget(0, 5)
        self.history_table.setHorizontalHeaderLabels(
            ["Type", "Revision / status", "Created", "ID", "Exact dependency / source"]
        )
        self.history_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.history_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.history_table.horizontalHeader().setStretchLastSection(True)
        self.history_table.itemSelectionChanged.connect(self.open_selected)
        layout.addWidget(self.history_table, 1)
        actions = QHBoxLayout()
        self.history_refresh = QPushButton("Reload persisted history")
        self.history_refresh.clicked.connect(self.refresh_history)
        self.export_button = QPushButton("Export selected complete snapshot JSON…")
        self.export_button.clicked.connect(self.export_selected)
        actions.addWidget(self.history_refresh)
        actions.addWidget(self.export_button)
        layout.addLayout(actions)
        self.detail_view = QTextEdit()
        self.detail_view.setReadOnly(True)
        self.detail_view.setPlaceholderText(
            "Select a saved record to reopen its full persisted snapshot and exact links."
        )
        layout.addWidget(self.detail_view, 1)
        return page

    def refresh_wells(self) -> None:
        try:
            with self._workspace().database.unit_of_work() as session:
                wells = WellRepository(session).list_wells()
            previous = self.well_combo.currentData() if hasattr(self, "well_combo") else None
            self.well_combo.blockSignals(True)
            self.well_combo.clear()
            for well in wells:
                self.well_combo.addItem(f"{well.name} — {well.id}", well.id)
            index = self.well_combo.findData(previous)
            self.well_combo.setCurrentIndex(index if index >= 0 else (0 if wells else -1))
            self.well_combo.blockSignals(False)
            self._refresh_sections()
        except Exception as exc:  # noqa: BLE001 - rendered as an actionable UI state
            self._show_error(exc)

    def _refresh_sections(self, *_args: Any) -> None:
        well_id = self.well_combo.currentData()
        try:
            with self._workspace().database.unit_of_work() as session:
                sections = WellRepository(session).list_sections(str(well_id)) if well_id else []
            previous = self.section_combo.currentData()
            self.section_combo.blockSignals(True)
            self.section_combo.clear()
            for section in sections:
                self.section_combo.addItem(f"{section.sequence}. {section.name}", section.id)
            self.section_combo.setCurrentIndex(
                self.section_combo.findData(previous) if previous else (0 if sections else -1)
            )
            self.section_combo.blockSignals(False)
            self.refresh_history()
        except Exception as exc:  # noqa: BLE001
            self._show_error(exc)

    def _scope(self) -> tuple[str, str]:
        well_id, section_id = self.well_combo.currentData(), self.section_combo.currentData()
        if not well_id or not section_id:
            raise ValueError("Select a registered well and exact hole section.")
        return str(well_id), str(section_id)

    def _actor_source(self, actor_widget: QLineEdit, source_widget: QLineEdit) -> tuple[str, str]:
        actor, source = actor_widget.text().strip(), source_widget.text().strip()
        if not actor:
            raise ValueError("Declared recorder attribution is required; it is not authenticated.")
        if not source:
            raise ValueError("A source reference is required; empty provenance is not accepted.")
        return actor, source

    def _selected(self, kind: str) -> str:
        selection = self.history_table.selectedItems()
        if not selection:
            raise ValueError("Select a persisted record in History / reopen / export first.")
        record_type = selection[0].data(Qt.ItemDataRole.UserRole)
        record_id = selection[0].data(Qt.ItemDataRole.UserRole + 1)
        if record_type != kind:
            raise ValueError(f"Selected record must be of type {kind}.")
        return str(record_id)

    def _set_program_choices(self) -> None:
        try:
            well_id, section_id = self._scope()
            programs = self._service().list_mud_programs(well_id=well_id, section_id=section_id)
        except (DrillingIntelligenceError, ValueError):
            programs = []
        for combo in (self.rheo_program, self.hyd_program):
            previous = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            for program in programs:
                label = f"r{program.revision} {'CURRENT' if program.is_current else 'SUPERSEDED'} — {program.title} — {program.id}"
                combo.addItem(label, program.id)
            combo.setCurrentIndex(combo.findData(previous) if previous else (0 if programs else -1))
            combo.blockSignals(False)

    def create_program(self) -> None:
        try:
            well_id, section_id = self._scope()
            actor, source = self._actor_source(self.program_author, self.program_source)
            properties = _json_value(
                self.program_properties.toPlainText(), "Target properties", list
            )
            assumptions = _json_value(self.program_assumptions.toPlainText(), "Assumptions", list)
            row = self._service().create_mud_program(
                well_id=well_id,
                section_id=section_id,
                title=self.program_title.text(),
                mud_system=self.program_system.currentText(),
                design_basis=self.program_basis.toPlainText(),
                source_reference=source,
                created_by=actor,
                properties=properties,
                assumptions=assumptions,
                drilling_program_id=self.program_drilling_program_id.text().strip(),
                drilling_program_section_id=self.program_e_mud_section_id.text().strip(),
            )
            self._show_success(
                f"Created Mud Program revision {row.revision} ({row.id}); review state is {row.review_status}."
            )
            self.refresh_history()
        except Exception as exc:  # noqa: BLE001
            self._show_error(exc)

    def revise_program(self) -> None:
        try:
            previous_id = self._selected("Mud Program")
            actor, source = self._actor_source(self.program_author, self.program_source)
            properties = _json_value(
                self.program_properties.toPlainText(), "Target properties", list
            )
            assumptions = _json_value(self.program_assumptions.toPlainText(), "Assumptions", list)
            row = self._service().revise_mud_program(
                previous_id,
                created_by=actor,
                title=self.program_title.text() or None,
                mud_system=self.program_system.currentText(),
                design_basis=self.program_basis.toPlainText() or None,
                source_reference=source,
                properties=properties,
                assumptions=assumptions,
            )
            self._show_success(
                f"Created revision {row.revision} superseding {row.supersedes_id}; prior revision retained."
            )
            self.refresh_history()
        except Exception as exc:  # noqa: BLE001
            self._show_error(exc)

    def review_program(self) -> None:
        try:
            revision_id = self._selected("Mud Program")
            actor = self.program_review_actor.text().strip()
            if not actor:
                raise ValueError(
                    "Declared reviewer attribution is required; it is not authenticated."
                )
            row = self._service().review_mud_program(
                revision_id,
                decision=self.program_review_decision.currentText(),
                actor=actor,
                note=self.program_review_note.text(),
            )
            self._show_success(
                f"Recorded declared review decision {row.review_status} on exact revision {row.id}; this does not authenticate the reviewer."
            )
            self.refresh_history()
        except Exception as exc:  # noqa: BLE001
            self._show_error(exc)

    def save_rheology(self) -> None:
        try:
            well_id, section_id = self._scope()
            actor, source = self._actor_source(self.rheo_author, self.rheo_source)
            readings = _json_value(self.rheo_readings.toPlainText(), "Rheology readings", dict)
            program_id = str(self.rheo_program.currentData() or "")
            measured_md = self.rheo_md.text().strip()
            row = self._service().save_rheology_test(
                well_id=well_id,
                section_id=section_id,
                mud_program_revision_id=program_id,
                sample_id=self.rheo_sample.text(),
                sample_kind=self.rheo_kind.currentText(),
                readings=readings,
                measured_at_text=self.rheo_timestamp.text(),
                measured_md=measured_md or None,
                measured_md_unit=self.rheo_md_unit.currentText(),
                instrument_model=self.rheo_model.text(),
                instrument_geometry=self.rheo_geometry.currentText(),
                calibration_reference=self.rheo_calibration.text(),
                source_reference=source,
                created_by=actor,
            )
            try:
                calculation, fit, created = self._service().calculate_rheology(
                    row.id, model=self.rheo_fit.currentText(), created_by=actor
                )
            except Exception as exc:  # noqa: BLE001 - raw sample is already committed
                self._show_error(
                    RuntimeError(f"Raw sample {row.id} was appended, but no fit was saved: {exc}")
                )
                self.refresh_history()
                return
            self._show_success(
                f"Raw test {row.id} appended; calculation {calculation.id} {'created' if created else 'reopened'}. "
                f"Method {fit.method_id}; qualification {fit.qualification_status}."
            )
            self.refresh_history()
        except Exception as exc:  # noqa: BLE001
            self._show_error(exc)

    def review_rheology(self) -> None:
        try:
            test_id = self._selected("Rheology test")
            actor = self.rheo_review_actor.text().strip()
            if not actor:
                raise ValueError(
                    "Declared reviewer attribution is required; it is not authenticated."
                )
            row = self._service().review_rheology_test(
                test_id, decision=self.rheo_review_decision.currentText(), actor=actor
            )
            self._show_success(
                f"Recorded declared value decision {row.review_status} for sample {row.id}; source verification and technical qualification remain separate."
            )
            self.refresh_history()
        except Exception as exc:  # noqa: BLE001
            self._show_error(exc)

    def _hydraulic_payload(self, *, revise_case_id: str = "") -> tuple[Any, Any, bool]:
        well_id, section_id = self._scope()
        actor, source = self._actor_source(self.hyd_author, self.hyd_source)
        program_id = str(self.hyd_program.currentData() or "")
        if not program_id:
            raise ValueError(
                "Select an exact saved Mud Program revision; density is taken from its target."
            )
        segments = _json_value(self.hyd_segments.toPlainText(), "Hydraulic geometry", list)
        nozzles = _json_value(self.hyd_nozzles.text(), "Nozzle diameters", list)
        return self._service().calculate_hydraulic_case(
            well_id=well_id,
            section_id=section_id,
            title=self.hyd_title.text(),
            mud_program_revision_id=program_id,
            revise_case_id=revise_case_id,
            bha_report_id=self.hyd_bha_id.text().strip(),
            bit_record_id=self.hyd_bit_id.text().strip(),
            rheology_calculation_id=self.hyd_rheology_calculation_id.text().strip(),
            rheology_test_id=self.hyd_rheology_test_id.text().strip(),
            flow_rate=self.hyd_flow.text(),
            flow_rate_unit=self.hyd_flow_unit.currentText(),
            rheology_model=self.hyd_model.currentText(),
            dynamic_viscosity=self.hyd_viscosity.text() or None,
            dynamic_viscosity_unit=self.hyd_viscosity_unit.currentText(),
            bottom_tvd=self.hyd_tvd.text(),
            depth_unit=self.hyd_depth_unit.currentText(),
            segments=segments,
            bit_nozzles_mm=nozzles,
            nozzle_discharge_coefficient=self.hyd_cd.text(),
            surface_pressure_loss=self.hyd_surface_loss.text() or None,
            pressure_unit=self.hyd_pressure_unit.currentText(),
            pump_max_pressure=self.hyd_pump_pressure.text() or None,
            pump_max_flow=self.hyd_pump_flow.text() or None,
            pump_max_flow_unit=self.hyd_pump_flow_unit.currentText(),
            source_reference=source,
            created_by=actor,
        )

    def calculate_hydraulics(self) -> None:
        try:
            case, result, created = self._hydraulic_payload()
            self._show_success(
                f"Hydraulic case {case.id} {'created' if created else 'reopened'}; "
                f"execution {result.execution_status}; qualification {result.qualification_status}; "
                f"system total {'incomplete (surface loss not supplied)' if result.total_system_pressure_pa is None else f'{result.total_system_pressure_pa:.6g} Pa'}."
            )
            self.refresh_history()
        except Exception as exc:  # noqa: BLE001
            self._show_error(exc)

    def revise_hydraulics(self) -> None:
        try:
            previous_id = self._selected("Hydraulic case")
            case, _result, _created = self._hydraulic_payload(revise_case_id=previous_id)
            self._show_success(
                f"Saved hydraulic case revision {case.revision} superseding {previous_id}; exact prior inputs remain persisted."
            )
            self.refresh_history()
        except Exception as exc:  # noqa: BLE001
            self._show_error(exc)

    def refresh_history(self, *_args: Any) -> None:
        if not hasattr(self, "history_table"):
            return
        self._history.clear()
        self.history_table.setRowCount(0)
        if not self.well_combo.currentData() or not self.section_combo.currentData():
            self._set_program_choices()
            return
        try:
            well_id, section_id = self._scope()
            service = self._service()
            programs = service.list_mud_programs(well_id=well_id, section_id=section_id)
            tests = service.list_rheology_tests(well_id=well_id, section_id=section_id)
            cases = service.list_hydraulic_cases(well_id=well_id, section_id=section_id)
            entries: list[tuple[str, str, str, str, str, dict[str, Any]]] = []
            for row in programs:
                properties = [_row_payload(prop) for prop in service.properties_for_program(row.id)]
                payload = {
                    "record_type": "Mud Program",
                    "revision": _row_payload(row),
                    "properties": properties,
                }
                entries.append(
                    (
                        "Mud Program",
                        f"r{row.revision} {'CURRENT' if row.is_current else 'SUPERSEDED'} · {row.review_status}",
                        row.created_at.isoformat() if row.created_at else "",
                        row.id,
                        row.source_reference or "",
                        payload,
                    )
                )
            for row in tests:
                with self._workspace().database.read_only() as session:
                    readings = list(
                        session.execute(
                            select(MudRheologyReading)
                            .where(MudRheologyReading.test_id == row.id)
                            .order_by(MudRheologyReading.rpm.desc())
                        ).scalars()
                    )
                payload = {
                    "record_type": "Rheology test",
                    "test": _row_payload(row),
                    "readings": [_row_payload(item) for item in readings],
                }
                entries.append(
                    (
                        "Rheology test",
                        f"{row.review_status} · {'CURRENT' if row.is_current else 'SUPERSEDED'}",
                        row.created_at.isoformat() if row.created_at else "",
                        row.id,
                        row.source_reference or "",
                        payload,
                    )
                )
            for row in cases:
                with self._workspace().database.read_only() as session:
                    segments = list(
                        session.execute(
                            select(HydraulicCaseSegment)
                            .where(HydraulicCaseSegment.hydraulic_case_id == row.id)
                            .order_by(HydraulicCaseSegment.sequence)
                        ).scalars()
                    )
                    calculation = (
                        session.get(Calculation, row.calculation_id) if row.calculation_id else None
                    )
                payload = {
                    "record_type": "Hydraulic case",
                    "case": _row_payload(row),
                    "segments": [_row_payload(item) for item in segments],
                    "calculation": _row_payload(calculation) if calculation else None,
                }
                entries.append(
                    (
                        "Hydraulic case",
                        f"r{row.revision} {'CURRENT' if row.is_current else 'SUPERSEDED'} · {row.qualification_status}",
                        row.created_at.isoformat() if row.created_at else "",
                        row.id,
                        row.mud_program_revision_id,
                        payload,
                    )
                )
            self.history_table.setRowCount(len(entries))
            for index, (kind, state, created, record_id, dependency, payload) in enumerate(entries):
                self._history[(kind, record_id)] = payload
                values = (kind, state, created, record_id, dependency)
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    if column == 0:
                        item.setData(Qt.ItemDataRole.UserRole, kind)
                        item.setData(Qt.ItemDataRole.UserRole + 1, record_id)
                    self.history_table.setItem(index, column, item)
            self._set_program_choices()
        except Exception as exc:  # noqa: BLE001
            self._show_error(exc)

    def open_selected(self) -> None:
        selected = self.history_table.selectedItems()
        if not selected:
            return
        kind = selected[0].data(Qt.ItemDataRole.UserRole)
        record_id = selected[0].data(Qt.ItemDataRole.UserRole + 1)
        payload = self._history.get((str(kind), str(record_id)))
        if payload:
            self.detail_view.setPlainText(
                json.dumps(payload, indent=2, ensure_ascii=False, default=str, sort_keys=True)
            )
            if kind == "Mud Program":
                revision = payload["revision"]
                self.program_title.setText(revision.get("title") or "")
                self.program_basis.setPlainText(revision.get("design_basis") or "")
                self.program_source.setText(revision.get("source_reference") or "")
                self.program_system.setCurrentText(revision.get("mud_system") or "UNSPECIFIED")
                self.program_drilling_program_id.setText(revision.get("drilling_program_id") or "")
                self.program_e_mud_section_id.setText(
                    revision.get("drilling_program_section_id") or ""
                )
                self.program_properties.setPlainText(
                    json.dumps(
                        payload.get("properties", []), indent=2, ensure_ascii=False, default=str
                    )
                )
                self.program_assumptions.setPlainText(
                    json.dumps(revision.get("assumptions") or [], indent=2, ensure_ascii=False)
                )
            elif kind == "Rheology test":
                test = payload["test"]
                self.rheo_sample.setText(test.get("sample_id") or "")
                self.rheo_model.setText(test.get("instrument_model") or "")
                self.rheo_source.setText(test.get("source_reference") or "")
                self.rheo_geometry.setCurrentText(
                    test.get("instrument_geometry") or "DECLARED_OTHER"
                )
                self.rheo_timestamp.setText(test.get("measured_at") or "")
                self.rheo_readings.setPlainText(
                    json.dumps(
                        {
                            str(row["rpm"]): row["dial_reading"]
                            for row in payload.get("readings", [])
                        },
                        indent=2,
                    )
                )
                program_index = self.rheo_program.findData(test.get("mud_program_revision_id"))
                if program_index >= 0:
                    self.rheo_program.setCurrentIndex(program_index)
            elif kind == "Hydraulic case":
                case = payload["case"]
                self.hyd_title.setText(case.get("title") or "")
                self.hyd_flow.setText(str(case.get("flow_rate_m3_s") or ""))
                self.hyd_flow_unit.setCurrentText("m3/s")
                self.hyd_model.setCurrentText(case.get("rheology_model") or "NEWTONIAN")
                self.hyd_viscosity.setText(str(case.get("dynamic_viscosity_pa_s") or ""))
                self.hyd_viscosity_unit.setCurrentText("Pa.s")
                self.hyd_tvd.setText(str(case.get("tvd_bottom_m") or ""))
                self.hyd_depth_unit.setCurrentText("m")
                self.hyd_program.setCurrentIndex(
                    self.hyd_program.findData(case.get("mud_program_revision_id"))
                )
                self.hyd_bha_id.setText(case.get("bha_report_id") or "")
                self.hyd_bit_id.setText(case.get("bit_record_id") or "")
                self.hyd_rheology_calculation_id.setText(case.get("rheology_calculation_id") or "")
                self.hyd_rheology_test_id.setText(case.get("rheology_test_id") or "")
                self.hyd_nozzles.setText(json.dumps(case.get("bit_nozzles_mm") or []))
                self.hyd_cd.setText(str(case.get("nozzle_discharge_coefficient") or ""))
                self.hyd_surface_loss.setText(
                    str(
                        case.get("surface_pressure_loss_pa")
                        if case.get("surface_pressure_loss_pa") is not None
                        else ""
                    )
                )
                self.hyd_pressure_unit.setCurrentText("Pa")
                self.hyd_pump_pressure.setText(
                    str(
                        case.get("pump_max_pressure_pa")
                        if case.get("pump_max_pressure_pa") is not None
                        else ""
                    )
                )
                self.hyd_pump_flow.setText(
                    str(
                        case.get("pump_max_flow_m3_s")
                        if case.get("pump_max_flow_m3_s") is not None
                        else ""
                    )
                )
                self.hyd_pump_flow_unit.setCurrentText("m3/s")
                self.hyd_source.setText(case.get("source_reference") or "")
                segment_payload = []
                for row in payload.get("segments", []):
                    item = {
                        "kind": row["segment_kind"],
                        "label": row["label"],
                        "length": row["length_m"],
                        "length_unit": "m",
                        "source_reference": row.get("source_reference") or "",
                        "bha_component_id": row.get("bha_component_id"),
                        "depth_unit": "m",
                    }
                    for source_key, target_key in (
                        ("md_top_m", "md_top"),
                        ("md_bottom_m", "md_bottom"),
                        ("tvd_bottom_m", "tvd_bottom"),
                    ):
                        if row.get(source_key) is not None:
                            item[target_key] = row[source_key]
                    for source_key in (
                        "pipe_internal_diameter_m",
                        "annulus_inner_diameter_m",
                        "annulus_outer_diameter_m",
                    ):
                        if row.get(source_key) is not None:
                            item[source_key.removesuffix("_m")] = row[source_key]
                    item["diameter_unit"] = "m"
                    segment_payload.append(item)
                self.hyd_segments.setPlainText(
                    json.dumps(segment_payload, indent=2, ensure_ascii=False)
                )

    def export_selected(self) -> None:
        selected = self.history_table.selectedItems()
        if not selected:
            self._show_error(ValueError("Select a persisted record before exporting."))
            return
        kind = str(selected[0].data(Qt.ItemDataRole.UserRole))
        record_id = str(selected[0].data(Qt.ItemDataRole.UserRole + 1))
        payload = self._history.get((kind, record_id))
        if payload is None:
            self._show_error(ValueError("Selected record is not loaded; reload persisted history."))
            return
        path, _filter = QFileDialog.getSaveFileName(
            self, "Export engineering snapshot", f"{record_id}.json", "JSON (*.json)"
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(
                    payload, stream, indent=2, ensure_ascii=False, default=str, sort_keys=True
                )
                stream.write("\n")
            self._show_success(f"Exported persisted {kind} snapshot to {path}.")
        except OSError as exc:
            self._show_error(exc)

    def _show_success(self, message: str) -> None:
        self.status_label.setText(message)

    def _show_error(self, exc: Exception) -> None:
        self.status_label.setText(f"Operation refused or failed: {exc}")
