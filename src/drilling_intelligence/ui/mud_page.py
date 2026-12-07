"""Mud Engineering workspace for a persisted, source-cited Bingham rheology slice.

The page intentionally labels the method NOT_QUALIFIED. It records raw 600/300 rpm
readings and source references, runs the two-point derivation, and reopens the exact
calculation snapshot; it does not prescribe mud treatments or approve design values.
"""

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
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..core.errors import DrillingIntelligenceError
from ..engineering.repository import EngineeringRepository
from ..engineering.service import EngineeringService
from ..wells.repository import WellRepository

_METHOD_ID = "mud.rheology.bingham_600_300"


class MudEngineeringPage(QWidget):
    """Write-capable first Mud Engineering slice: input, calculate, persist, reopen, export."""

    def __init__(self, workspace_getter: Callable[[], Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._workspace_getter = workspace_getter
        self._build_ui()
        self.refresh()

    def _workspace(self) -> Any:
        workspace = self._workspace_getter()
        if workspace is None:
            raise DrillingIntelligenceError("no workspace is open")
        return workspace

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        intro = QLabel(
            "<b>Mud Engineering — rheology slice</b><br>"
            "Bingham Plastic PV/YP from measured 600/300 rpm readings. "
            "Executable, <b>NOT_QUALIFIED</b>; not a Mud Program or treatment recommendation."
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        scope_box = QGroupBox("Well and hole-section scope")
        scope_form = QFormLayout(scope_box)
        self.well_combo = QComboBox()
        self.section_combo = QComboBox()
        self.refresh_button = QPushButton("Refresh wells and history")
        self.refresh_button.clicked.connect(self.refresh)
        scope_form.addRow("Well", self.well_combo)
        scope_form.addRow("Hole section", self.section_combo)
        scope_form.addRow(self.refresh_button)
        root.addWidget(scope_box)
        self.well_combo.currentIndexChanged.connect(self._refresh_sections_and_history)
        self.section_combo.currentIndexChanged.connect(self.refresh_history)

        input_box = QGroupBox("Measured rheology inputs — preserve source context")
        form = QFormLayout(input_box)
        self.viscometer_input = QLineEdit()
        self.viscometer_input.setPlaceholderText(
            "manufacturer/model or declared instrument description"
        )
        self.sample_input = QLineEdit()
        self.sample_input.setPlaceholderText("sample/test ID (optional)")
        self.theta600_input = QLineEdit()
        self.theta600_input.setPlaceholderText("600 rpm dial reading")
        self.source600_input = QLineEdit()
        self.source600_input.setPlaceholderText("required source reference for this reading")
        self.locator600_input = QLineEdit()
        self.locator600_input.setPlaceholderText(
            'optional locator JSON object, e.g. {"page":2,"row":4}'
        )
        self.theta300_input = QLineEdit()
        self.theta300_input.setPlaceholderText("300 rpm dial reading")
        self.source300_input = QLineEdit()
        self.source300_input.setPlaceholderText("required source reference for this reading")
        self.locator300_input = QLineEdit()
        self.locator300_input.setPlaceholderText(
            'optional locator JSON object, e.g. {"page":2,"row":5}'
        )
        self.temperature_input = QLineEdit()
        self.temperature_input.setPlaceholderText("optional measured sample temperature")
        self.temperature_unit = QComboBox()
        self.temperature_unit.addItems(["degC", "degF"])
        temp_row = QHBoxLayout()
        temp_row.addWidget(self.temperature_input)
        temp_row.addWidget(self.temperature_unit)
        form.addRow("Viscometer", self.viscometer_input)
        form.addRow("Sample ID", self.sample_input)
        form.addRow("600 rpm reading (lb/100 ft² dial scale)", self.theta600_input)
        form.addRow("600 rpm source", self.source600_input)
        form.addRow("600 rpm locator (JSON)", self.locator600_input)
        form.addRow("300 rpm reading (lb/100 ft² dial scale)", self.theta300_input)
        form.addRow("300 rpm source", self.source300_input)
        form.addRow("300 rpm locator (JSON)", self.locator300_input)
        form.addRow("Measurement temperature (not used in formula)", temp_row)
        self.actor_input = QLineEdit()
        self.actor_input.setPlaceholderText(
            "required declared recorder attribution; not authentication"
        )
        form.addRow("Recorded by", self.actor_input)
        actions = QHBoxLayout()
        self.calculate_button = QPushButton("Calculate and save PV / YP")
        self.calculate_button.clicked.connect(self.calculate)
        self.export_button = QPushButton("Export selected calculation JSON…")
        self.export_button.clicked.connect(self.export_selected)
        actions.addWidget(self.calculate_button)
        actions.addWidget(self.export_button)
        form.addRow(actions)
        root.addWidget(input_box)

        history_box = QGroupBox("Persisted Mud rheology calculations")
        history_layout = QVBoxLayout(history_box)
        self.history_table = QTableWidget(0, 6)
        self.history_table.setHorizontalHeaderLabels(
            ["Created", "Section", "PV (cP)", "YP (lb/100 ft²)", "Qualification", "Calculation ID"]
        )
        self.history_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.history_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.history_table.horizontalHeader().setStretchLastSection(True)
        self.history_table.itemSelectionChanged.connect(self.open_selected)
        self.result_view = QTextEdit()
        self.result_view.setReadOnly(True)
        self.result_view.setPlaceholderText(
            "Select a saved result to reopen its complete input/output snapshot."
        )
        self.result_view.setMaximumHeight(180)
        history_layout.addWidget(self.history_table)
        history_layout.addWidget(self.result_view)
        root.addWidget(history_box, 1)
        self.status_label = QLabel("No calculation selected.")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

    def refresh(self) -> None:
        try:
            with self._workspace().database.unit_of_work() as session:
                wells = WellRepository(session).list_wells()
            current = self.well_combo.currentData()
            self.well_combo.blockSignals(True)
            self.well_combo.clear()
            for well in wells:
                self.well_combo.addItem(f"{well.name} — {well.id}", well.id)
            index = self.well_combo.findData(current)
            self.well_combo.setCurrentIndex(index if index >= 0 else (0 if wells else -1))
            self.well_combo.blockSignals(False)
            self._refresh_sections_and_history()
        except Exception as exc:  # noqa: BLE001 - shown as an actionable page error
            self.well_combo.blockSignals(False)
            self.status_label.setText(f"Cannot load Mud workspace: {exc}")

    def _refresh_sections_and_history(self, *_args: Any) -> None:
        well_id = self.well_combo.currentData()
        current = self.section_combo.currentData()
        try:
            with self._workspace().database.unit_of_work() as session:
                sections = WellRepository(session).list_sections(str(well_id)) if well_id else []
            self.section_combo.blockSignals(True)
            self.section_combo.clear()
            self.section_combo.addItem("Well-wide", "")
            for section in sections:
                self.section_combo.addItem(f"{section.sequence}. {section.name}", section.id)
            index = self.section_combo.findData(current)
            self.section_combo.setCurrentIndex(index if index >= 0 else 0)
            self.section_combo.blockSignals(False)
            self.refresh_history()
        except Exception as exc:  # noqa: BLE001
            self.section_combo.blockSignals(False)
            self.status_label.setText(f"Cannot load hole sections: {exc}")

    def refresh_history(self, *_args: Any) -> None:
        well_id = self.well_combo.currentData()
        if not well_id:
            self.history_table.setRowCount(0)
            return
        section_id = str(self.section_combo.currentData() or "")
        try:
            with self._workspace().database.unit_of_work() as session:
                rows = EngineeringRepository(session).calculations_for(
                    well_id=str(well_id), section_id=section_id, limit=500
                )
            rows = [row for row in rows if row.method_id == _METHOD_ID]
            self.history_table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                outputs = row.outputs or {}
                pv = (outputs.get("plastic_viscosity") or {}).get("value", "")
                yp = (outputs.get("yield_point") or {}).get("value", "")
                values = (
                    row.created_at.isoformat() if row.created_at else "",
                    row.section_id or "Well-wide",
                    str(pv),
                    str(yp),
                    str((row.validation or {}).get("qualification_status", "UNKNOWN")),
                    row.id,
                )
                for column, value in enumerate(values):
                    cell = QTableWidgetItem(value)
                    if column == 5:
                        cell.setData(Qt.ItemDataRole.UserRole, row.id)
                    self.history_table.setItem(index, column, cell)
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"Cannot load Mud calculation history: {exc}")

    @staticmethod
    def _locator(text: str, label: str) -> dict[str, Any] | None:
        value = text.strip()
        if not value:
            return None
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"{label} locator JSON is invalid at line {exc.lineno}, column {exc.colno}."
            ) from exc
        if not isinstance(parsed, dict) or not parsed:
            raise ValueError(f"{label} locator must be a non-empty JSON object.")
        return parsed

    def calculate(self) -> None:
        well_id = self.well_combo.currentData()
        if not well_id:
            self.status_label.setText("Select a registered well first.")
            return
        actor = self.actor_input.text().strip()
        if not actor:
            self.status_label.setText(
                "Enter the declared recorder attribution; the application does not authenticate this value."
            )
            return
        try:
            theta600 = float(self.theta600_input.text().strip())
            theta300 = float(self.theta300_input.text().strip())
            temperature_text = self.temperature_input.text().strip()
            temperature = float(temperature_text) if temperature_text else None
            with self._workspace().database.unit_of_work() as session:
                row, created = EngineeringService.for_workspace(
                    self._workspace()
                ).record_mud_bingham_rheology(
                    well_id=str(well_id),
                    section_id=str(self.section_combo.currentData() or ""),
                    theta_600=theta600,
                    theta_300=theta300,
                    source_reference_600=self.source600_input.text(),
                    source_reference_300=self.source300_input.text(),
                    locator_600=self._locator(self.locator600_input.text(), "600 rpm"),
                    locator_300=self._locator(self.locator300_input.text(), "300 rpm"),
                    sample_id=self.sample_input.text(),
                    viscometer_model=self.viscometer_input.text(),
                    temperature_value=temperature,
                    temperature_unit=self.temperature_unit.currentText()
                    if temperature is not None
                    else "",
                    created_by=actor,
                    session=session,
                )
            qualification = (row.validation or {}).get("qualification_status", "UNKNOWN")
            self.status_label.setText(
                f"{'Saved' if created else 'Existing identical result reopened'} {row.id}; "
                f"PV={(row.outputs or {}).get('plastic_viscosity', {}).get('value')} cP; "
                f"YP={(row.outputs or {}).get('yield_point', {}).get('value')} lb/100 ft²; "
                f"{qualification}. Source references are declared, not independently verified."
            )
            self.refresh_history()
            self._select_calculation(row.id)
        except (TypeError, ValueError, DrillingIntelligenceError) as exc:
            self.status_label.setText(f"Mud rheology input was not accepted: {exc}")
        except Exception as exc:  # noqa: BLE001 - fail visibly; never display stale results as new
            self.status_label.setText(f"Mud rheology calculation failed: {exc}")

    def _select_calculation(self, calculation_id: str) -> None:
        for row in range(self.history_table.rowCount()):
            cell = self.history_table.item(row, 5)
            if cell is not None and cell.data(Qt.ItemDataRole.UserRole) == calculation_id:
                self.history_table.selectRow(row)
                self.open_selected()
                return

    def open_selected(self) -> None:
        selected = self.history_table.selectionModel().selectedRows()
        if not selected:
            return
        row_index = selected[0].row()
        cell = self.history_table.item(row_index, 5)
        calculation_id = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        if not calculation_id:
            return
        try:
            with self._workspace().database.unit_of_work() as session:
                row = EngineeringRepository(session).get_calculation(str(calculation_id))
            payload = {
                "calculation_id": row.id,
                "revision": row.revision,
                "supersedes_id": row.supersedes_id,
                "method_id": row.method_id,
                "method_version": row.method_version,
                "calculation_type": row.calculation_type,
                "well_id": row.well_id,
                "section_id": row.section_id,
                "record_state": row.record_state,
                "inputs": row.inputs,
                "outputs": row.outputs,
                "assumptions": row.assumptions,
                "validation": row.validation,
                "provenance": row.provenance,
                "created_by": row.created_by,
                "qualification_status": (row.validation or {}).get("qualification_status"),
            }
            self.result_view.setPlainText(
                json.dumps(payload, ensure_ascii=False, indent=2, default=str)
            )
        except Exception as exc:  # noqa: BLE001
            self.result_view.setPlainText(f"Cannot reopen calculation: {exc}")

    def export_selected(self) -> None:
        selected = self.history_table.selectionModel().selectedRows()
        if not selected:
            self.status_label.setText("Select a persisted calculation to export.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Mud calculation", "mud-rheology.json", "JSON (*.json)"
        )
        if not path:
            return
        cell = self.history_table.item(selected[0].row(), 5)
        calculation_id = cell.data(Qt.ItemDataRole.UserRole) if cell else None
        if not calculation_id:
            self.status_label.setText("Selected calculation identity is missing.")
            return
        try:
            with self._workspace().database.unit_of_work() as session:
                row = EngineeringRepository(session).get_calculation(str(calculation_id))
                payload = {
                    "calculation_id": row.id,
                    "method_id": row.method_id,
                    "method_version": row.method_version,
                    "well_id": row.well_id,
                    "section_id": row.section_id,
                    "inputs": row.inputs,
                    "outputs": row.outputs,
                    "assumptions": row.assumptions,
                    "validation": row.validation,
                    "provenance": row.provenance,
                    "qualification_status": (row.validation or {}).get("qualification_status"),
                }
            with open(path, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2, default=str)
                stream.write("\n")
            self.status_label.setText(f"Exported calculation JSON: {path}")
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(f"Mud calculation export failed: {exc}")
