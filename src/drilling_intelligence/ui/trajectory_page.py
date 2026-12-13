"""Trajectory engineering workspace page (Phase 5).

A real, write-capable screen: edit/import survey stations, validate them, run the
approved ``survey.minimum_curvature`` V1 calculation with an explicit confirmation,
and read back the persisted per-station results - plus a 2D plan/vertical-section
plot drawn with QPainter (no extra dependency).

Conventions are declared, not assumed: the north reference and datum are caller
inputs; the platform computes geometry only.
"""

from __future__ import annotations

import csv
import hashlib
import json
from itertools import pairwise
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.errors import DrillingIntelligenceError
from ..engineering.repository import EngineeringRepository
from ..engineering.service import EngineeringService
from ..engineering.trajectory import (
    SUPPORTED_MD_UNITS,
    TRAJECTORY_METHOD_ID,
    TRAJECTORY_METHOD_VERSION,
    StationInput,
    validate_stations,
)
from ..operations.service import OperationalService
from ..wells.repository import WellRepository

_STATION_COLUMNS = ("MD", "Inclination (deg)", "Azimuth (deg)")


class _PlotWidget(QWidget):
    """Minimal 2D plot: plan view (N-E) and vertical section (TVD vs MD)."""

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(220)
        self._stations: list[dict[str, float]] = []
        self._md_unit = "m"

    def set_stations(self, stations: list[dict[str, float]], md_unit: str) -> None:
        self._stations = stations
        self._md_unit = md_unit
        self.update()

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("white"))
        if len(self._stations) < 2:
            painter.setPen(QPen(QColor("gray")))
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, "no trajectory computed yet"
            )
            return
        w, h = self.width(), self.height()
        half_w, half_h = w // 2, h - 30
        ns = [s["northing"] for s in self._stations]
        es = [s["easting"] for s in self._stations]
        tvds = [s["tvd"] for s in self._stations]
        mds = [s["md"] for s in self._stations]

        def draw_panel(
            x0: int,
            series_x: list[float],
            series_y: list[float],
            x_label: str,
            y_label: str,
            title: str,
        ) -> None:
            painter.setPen(QPen(QColor("black")))
            painter.drawText(x0 + 4, 14, title)
            xs, ys = series_x, series_y
            x_min, x_max = min(xs), max(xs)
            y_min, y_max = min(ys), max(ys)
            if x_max - x_min < 1e-12:
                x_max = x_min + 1.0
            if y_max - y_min < 1e-12:
                y_max = y_min + 1.0
            pad = 24
            pw, ph = half_w - pad - 8, half_h - pad - 8
            painter.drawRect(x0 + pad, pad, pw, ph)
            pts = []
            for x, y in zip(xs, ys, strict=True):
                px = x0 + pad + (x - x_min) / (x_max - x_min) * pw
                py = pad + ph - (y - y_min) / (y_max - y_min) * ph
                pts.append((px, py))
            painter.setPen(QPen(QColor("darkblue"), 2))
            for (x1, y1), (x2, y2) in pairwise(pts):
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))
            painter.setPen(QPen(QColor("black")))
            painter.drawText(x0 + pad, pad + ph + 14, x_label)
            painter.drawText(x0 + 4, pad + ph // 2, y_label)

        draw_panel(0, es, ns, f"E ({self._md_unit})", f"N ({self._md_unit})", "Plan view (N-E)")
        draw_panel(
            half_w, mds, tvds, f"MD ({self._md_unit})", f"TVD ({self._md_unit})", "Vertical section"
        )


class TrajectoryPage(QWidget):
    """Survey station editor + minimum-curvature V1 workbench for one well."""

    def __init__(self, current_workspace: Any) -> None:
        super().__init__()
        self._workspace = current_workspace
        self._well_id: str = ""
        self._stations: list[dict[str, Any]] = []
        self._survey_run_id = ""
        self._supersedes_id = ""
        self._last_result: Any = None
        self._build_ui()

    # -- UI ---------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.addWidget(
            QLabel(
                "<b>Trajectory workspace</b> — edit or import survey stations, validate, then run "
                f"<b>{TRAJECTORY_METHOD_ID} v{TRAJECTORY_METHOD_VERSION}</b> (minimum curvature). "
                "North reference and datum are your declared assumptions; the app computes geometry only."
            )
        )
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Well"))
        self.well_combo = QComboBox()
        self.well_combo.currentIndexChanged.connect(self._well_changed)
        controls.addWidget(self.well_combo, 1)
        controls.addWidget(QLabel("Survey run"))
        self.run_combo = QComboBox()
        self.run_combo.currentIndexChanged.connect(self._run_changed)
        controls.addWidget(self.run_combo, 1)
        self.load_run_button = QPushButton("Load stations from run")
        self.load_run_button.clicked.connect(self._load_run)
        controls.addWidget(self.load_run_button)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        controls.addWidget(self.refresh_button)
        root.addLayout(controls)

        form = QFormLayout()
        self.md_unit_combo = QComboBox()
        self.md_unit_combo.addItems(sorted(SUPPORTED_MD_UNITS))
        self.north_combo = QComboBox()
        self.north_combo.addItems(["grid", "true", "magnetic"])
        self.datum_input = QLineEdit()
        self.datum_input.setPlaceholderText(
            "declared datum, e.g. ED50 (required for real coordinates)"
        )
        self.vs_az_input = QLineEdit()
        self.vs_az_input.setPlaceholderText(
            "optional vertical-section azimuth (deg); default = final closure azimuth"
        )
        self.tie_tvd_input = QLineEdit()
        self.tie_northing_input = QLineEdit()
        self.tie_easting_input = QLineEdit()
        self.coordinate_reference_input = QLineEdit()
        self.coordinate_reference_input.setPlaceholderText(
            "CRS / grid reference, e.g. owner-approved code"
        )
        form.addRow("MD unit", self.md_unit_combo)
        form.addRow("North reference", self.north_combo)
        form.addRow("Datum (required for absolute coordinates)", self.datum_input)
        form.addRow("Coordinate reference / CRS", self.coordinate_reference_input)
        form.addRow("Tie-in TVD (optional)", self.tie_tvd_input)
        form.addRow("Tie-in Northing (optional)", self.tie_northing_input)
        form.addRow("Tie-in Easting (optional)", self.tie_easting_input)
        form.addRow("VS azimuth (optional)", self.vs_az_input)
        root.addLayout(form)

        station_box = QGroupBox("Survey stations (editable)")
        s_layout = QVBoxLayout(station_box)
        self.station_table = QTableWidget(0, 3)
        self.station_table.setHorizontalHeaderLabels(_STATION_COLUMNS)
        self.station_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        s_layout.addWidget(self.station_table)
        station_buttons = QHBoxLayout()
        self.add_station_button = QPushButton("Add station")
        self.add_station_button.clicked.connect(self._add_station)
        self.remove_station_button = QPushButton("Remove selected")
        self.remove_station_button.clicked.connect(self._remove_station)
        self.import_csv_button = QPushButton("Import CSV…")
        self.import_csv_button.clicked.connect(self._import_csv)
        self.validate_button = QPushButton("Validate stations")
        self.validate_button.clicked.connect(self._validate)
        for b in (
            self.add_station_button,
            self.remove_station_button,
            self.import_csv_button,
            self.validate_button,
        ):
            station_buttons.addWidget(b)
        s_layout.addLayout(station_buttons)
        root.addWidget(station_box)

        run_box = QGroupBox(f"Run {TRAJECTORY_METHOD_ID} v{TRAJECTORY_METHOD_VERSION}")
        r_layout = QHBoxLayout(run_box)
        r_layout.addWidget(QLabel("Actor"))
        self.actor_input = QLineEdit()
        self.actor_input.setPlaceholderText("required actor")
        r_layout.addWidget(self.actor_input, 1)
        self.confirm_check = QPushButton("I explicitly confirmed execution")
        self.confirm_check.setCheckable(True)
        r_layout.addWidget(self.confirm_check)
        self.run_button = QPushButton("Run minimum-curvature V1")
        self.run_button.clicked.connect(self._run)
        r_layout.addWidget(self.run_button)
        root.addWidget(run_box)

        history_row = QHBoxLayout()
        history_row.addWidget(QLabel("Saved trajectory results"))
        self.history_combo = QComboBox()
        history_row.addWidget(self.history_combo, 1)
        self.load_result_button = QPushButton("Open saved result")
        self.load_result_button.clicked.connect(self._load_saved_calculation)
        history_row.addWidget(self.load_result_button)
        self.export_result_button = QPushButton("Export result JSON…")
        self.export_result_button.clicked.connect(self._export_saved_calculation)
        history_row.addWidget(self.export_result_button)
        root.addLayout(history_row)

        self.status_label = QLabel("No calculation run yet.")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        self.result_lineage_label = QLabel(
            "A saved result is shown as stored; no implicit recalculation."
        )
        self.result_lineage_label.setWordWrap(True)
        root.addWidget(self.result_lineage_label)

        splitter = QSplitter(Qt.Orientation.Vertical)
        self.result_table = QTableWidget(0, 10)
        self.result_table.setHorizontalHeaderLabels(
            [
                "MD",
                "Inc (deg)",
                "Az (deg)",
                "TVD",
                "Northing",
                "Easting",
                "Closure",
                "DLS (deg/MD unit)",
                "DLS (deg/30 m)",
                "DLS (deg/100 ft)",
            ]
        )
        self.result_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        splitter.addWidget(self.result_table)
        self.plot = _PlotWidget()
        splitter.addWidget(self.plot)
        root.addWidget(splitter, 1)
        self.refresh()

    # -- data -------------------------------------------------------------
    def refresh(self) -> None:
        if self._workspace() is None:
            return
        try:
            with self._workspace().database.read_only() as session:
                wells = WellRepository(session).list_wells()
                well_id = self.well_combo.currentData() or (wells[0].id if wells else "")
                self._well_id = well_id
                with_well = self.well_combo.blockSignals(True)
                self.well_combo.clear()
                for w in wells:
                    self.well_combo.addItem(str(w.name), str(w.id))
                idx = self.well_combo.findData(well_id)
                if idx >= 0:
                    self.well_combo.setCurrentIndex(idx)
                self.well_combo.blockSignals(with_well)
                ops = OperationalService.for_workspace(self._workspace())
                runs = ops.list_survey_runs(well_id=well_id, limit=100) if well_id else []
                selected_run = self.run_combo.currentData()
                self.run_combo.clear()
                self.run_combo.addItem("(manual / imported stations)", "")
                for r in runs:
                    self.run_combo.addItem(
                        f"{r.run_label or r.id[:12]} — {r.survey_date} [{r.station_count} st]", r.id
                    )
                run_index = self.run_combo.findData(selected_run)
                if run_index >= 0:
                    self.run_combo.setCurrentIndex(run_index)
                calculations = (
                    EngineeringRepository(session).calculations_for(well_id=well_id, limit=500)
                    if well_id
                    else []
                )
                self.history_combo.clear()
                self.history_combo.addItem("(new calculation)", "")
                for calculation in calculations:
                    if calculation.method_id == TRAJECTORY_METHOD_ID:
                        self.history_combo.addItem(
                            f"{calculation.id[:14]} — {calculation.status} — "
                            f"{calculation.created_at.isoformat(timespec='minutes') if calculation.created_at else 'undated'}",
                            calculation.id,
                        )
        except DrillingIntelligenceError as exc:
            self.status_label.setText(f"Load failed: {exc}")

    def _well_changed(self, _index: int) -> None:
        self._stations = []
        self._survey_run_id = ""
        self._supersedes_id = ""
        self.station_table.setRowCount(0)
        self.result_table.setRowCount(0)
        self.plot.set_stations([], self.md_unit_combo.currentText())
        self.refresh()

    def _run_changed(self, _index: int) -> None:
        return

    def _load_run(self) -> None:
        run_id = self.run_combo.currentData()
        if not run_id or self._workspace() is None:
            self.status_label.setText("Select a survey run first.")
            return
        try:
            ops = OperationalService.for_workspace(self._workspace())
            runs = ops.list_survey_runs(well_id=self._well_id, limit=5000)
            run = next((item for item in runs if str(item.id) == str(run_id)), None)
            stations = ops.list_survey_stations(survey_run_id=run_id, limit=5000)
            self._stations = [
                {
                    "md": float(station.md_value),
                    "inclination_deg": float(station.inclination_value),
                    "azimuth_deg": float(station.azimuth_value),
                    "md_unit": str(station.md_unit or "m"),
                    "station_id": str(station.id),
                    "survey_run_id": str(run_id),
                    "source_reference": (
                        f"document_version:{station.document_version_id}#"
                        f"{(station.attributes or {}).get('locator_ref') or station.id}"
                        if station.document_version_id
                        else f"survey_run:{run_id}/station:{station.id}"
                    ),
                    "source_sha256": str((run.attributes or {}).get("source_sha256") or "")
                    if run is not None
                    else "",
                }
                for station in stations
                if station.md_value is not None
                and station.inclination_value is not None
                and station.azimuth_value is not None
            ]
            self._survey_run_id = str(run_id)
            self._supersedes_id = ""
            if self._stations:
                self.md_unit_combo.setCurrentText(self._stations[0]["md_unit"])
            self._reload_station_table()
            self.status_label.setText(
                f"Loaded {len(self._stations)} stations from the selected run."
            )
        except (DrillingIntelligenceError, ValueError) as exc:
            self.status_label.setText(f"Load failed: {exc}")

    def _reload_station_table(self) -> None:
        self.station_table.setRowCount(len(self._stations))
        for row, st in enumerate(self._stations):
            for col, key in enumerate(("md", "inclination_deg", "azimuth_deg")):
                item = QTableWidgetItem(str(st.get(key, "")))
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, dict(st))
                self.station_table.setItem(row, col, item)

    @staticmethod
    def _station_inputs(stations: list[dict[str, Any]]) -> list[StationInput]:
        return [
            StationInput(
                md=float(station["md"]),
                inclination_deg=float(station["inclination_deg"]),
                azimuth_deg=float(station["azimuth_deg"]),
                md_unit=str(station.get("md_unit") or "m"),
                source_reference=str(station.get("source_reference") or ""),
            )
            for station in stations
        ]

    def _read_station_table(self) -> list[dict[str, Any]]:
        stations: list[dict[str, Any]] = []
        for row in range(self.station_table.rowCount()):
            values: list[float] = []
            for col in range(3):
                item = self.station_table.item(row, col)
                text = item.text().strip() if item else ""
                if not text:
                    raise DrillingIntelligenceError(
                        f"station row {row + 1}: empty value in column {col + 1}"
                    )
                values.append(float(text))  # ValueError surfaces as a validation error
            first_item = self.station_table.item(row, 0)
            metadata = first_item.data(Qt.ItemDataRole.UserRole) if first_item else None
            source = dict(metadata) if isinstance(metadata, dict) else {}
            stations.append(
                {
                    **source,
                    "md": values[0],
                    "inclination_deg": values[1],
                    "azimuth_deg": values[2],
                    "md_unit": self.md_unit_combo.currentText(),
                    "source_reference": str(source.get("source_reference") or "ui-editor"),
                }
            )
        return stations

    def _add_station(self) -> None:
        row = self.station_table.rowCount()
        self.station_table.insertRow(row)
        last_md = 0.0
        if self._stations:
            last_md = float(self._stations[-1]["md"])
        md_item = QTableWidgetItem(str(last_md + 100.0))
        md_item.setData(Qt.ItemDataRole.UserRole, {"source_reference": "ui-added-station"})
        self.station_table.setItem(row, 0, md_item)
        self.station_table.setItem(row, 1, QTableWidgetItem("0.0"))
        self.station_table.setItem(row, 2, QTableWidgetItem("0.0"))

    def _remove_station(self) -> None:
        row = self.station_table.currentRow()
        if row >= 0:
            self.station_table.removeRow(row)

    def _import_csv(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self, "Import survey stations CSV", "", "CSV (*.csv);;All files (*)"
        )
        if not path:
            return
        try:
            source_sha256 = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            with open(path, newline="", encoding="utf-8-sig") as handle:
                rows = list(csv.reader(handle))
            if not rows:
                raise DrillingIntelligenceError("CSV is empty")
            header = [h.strip().lower() for h in rows[0]]

            def col(*names: str) -> int:
                for name in names:
                    if name in header:
                        return header.index(name)
                raise DrillingIntelligenceError(
                    f"CSV header {header} has none of the required columns {names}"
                )

            md_c, inc_c, az_c = (
                col("md", "measured_depth", "depth"),
                col("inc", "inclination", "incl"),
                col("az", "azimuth", "azi"),
            )
            unit_c = (
                col("unit", "md_unit") if any(h in header for h in ("unit", "md_unit")) else None
            )
            stations: list[dict[str, Any]] = []
            for line_no, row in enumerate(rows[1:], start=2):
                if not any(cell.strip() for cell in row):
                    continue
                stations.append(
                    {
                        "md": float(row[md_c]),
                        "inclination_deg": float(row[inc_c]),
                        "azimuth_deg": float(row[az_c]),
                        "md_unit": (
                            row[unit_c].strip().lower()
                            if unit_c is not None and row[unit_c].strip()
                            else self.md_unit_combo.currentText()
                        ),
                        "source_reference": f"csv:{Path(path).name}#L{line_no}",
                        "source_sha256": source_sha256,
                        "source_row_number": line_no,
                    }
                )
            self._stations = stations
            self._survey_run_id = ""
            self._supersedes_id = ""
            self.run_combo.setCurrentIndex(0)
            if stations:
                self.md_unit_combo.setCurrentText(stations[0]["md_unit"])
            self._reload_station_table()
            self.status_label.setText(f"Imported {len(stations)} stations from {path}.")
        except (DrillingIntelligenceError, OSError, ValueError, IndexError) as exc:
            self.status_label.setText(f"CSV import failed: {exc}")

    def _validate(self) -> None:
        try:
            stations = self._station_inputs(self._read_station_table())
        except (DrillingIntelligenceError, TypeError, ValueError) as exc:
            self.status_label.setText(f"Cannot read stations: {exc}")
            return
        issues = validate_stations(stations)
        if issues:
            self.status_label.setText("Validation FAILED:\n- " + "\n- ".join(issues))
        else:
            self.status_label.setText(
                f"Validation OK: {len(stations)} stations, unit {stations[0].md_unit}."
            )

    def _tie_in_payload(self) -> dict[str, Any] | None:
        raw = [
            self.tie_tvd_input.text().strip(),
            self.tie_northing_input.text().strip(),
            self.tie_easting_input.text().strip(),
        ]
        if not any(raw):
            return None
        if not all(raw):
            raise DrillingIntelligenceError(
                "absolute coordinates require all three tie-in values: TVD, Northing and Easting"
            )
        crs = self.coordinate_reference_input.text().strip()
        datum = self.datum_input.text().strip()
        if not crs or not datum:
            raise DrillingIntelligenceError(
                "absolute coordinates require an explicit coordinate reference and datum"
            )
        return {
            "tvd": float(raw[0]),
            "northing": float(raw[1]),
            "easting": float(raw[2]),
            "unit": self.md_unit_combo.currentText(),
            "coordinate_reference": crs,
            "source_reference": "ui-declared-tie-in",
        }

    def _run(self) -> None:
        if self._workspace() is None:
            return
        if not self._well_id:
            self.status_label.setText("Select a well first.")
            return
        actor = self.actor_input.text().strip()
        if not actor:
            self.status_label.setText("An explicit actor is required.")
            return
        if not self.confirm_check.isChecked():
            self.status_label.setText("Tick the explicit execution confirmation first.")
            return
        try:
            stations = self._read_station_table()
            vs_az = self.vs_az_input.text().strip()
            vs_az_value = float(vs_az) if vs_az else None
            tie_in = self._tie_in_payload()
            source_run_id = str(self.run_combo.currentData() or "")
            issues = validate_stations(self._station_inputs(stations))
            if issues:
                raise DrillingIntelligenceError(
                    "survey stations failed validation: " + "; ".join(issues)
                )
        except (DrillingIntelligenceError, ValueError, TypeError) as exc:
            self.status_label.setText(f"Cannot run calculation: {exc}")
            return
        try:
            svc = EngineeringService.for_workspace(self._workspace())
            calc, _created = svc.record_trajectory_calculation(
                well_id=self._well_id,
                stations=stations,
                north_reference=self.north_combo.currentText(),
                datum=self.datum_input.text().strip(),
                vertical_section_azimuth_deg=vs_az_value,
                survey_run_id=source_run_id,
                tie_in=tie_in,
                created_by=actor,
                supersedes_id=self._supersedes_id,
            )
            # Display the immutable persisted payload, not a second in-memory calculation.
            output = dict(calc.outputs or {})
            self._last_result = output
            self._show_result_payload(output, calc.id, calc.provenance)
            self.status_label.setText(
                f"Persisted {calc.method_id} v{calc.method_version} ({calc.status}) — "
                f"{output.get('coordinate_mode', 'RELATIVE')} coordinates, "
                f"final TVD {output.get('final_tvd')} {output.get('md_unit')}. "
                "Computed geometry only; not independently qualified for field design."
            )
            self._supersedes_id = calc.id
            self.refresh()
        except DrillingIntelligenceError as exc:
            self.status_label.setText(f"Calculation refused/failed: {exc}")

    def _load_saved_calculation(self) -> None:
        calculation_id = str(self.history_combo.currentData() or "")
        if not calculation_id or self._workspace() is None:
            self.status_label.setText("Select a saved trajectory result first.")
            return
        try:
            with self._workspace().database.read_only() as session:
                calc = EngineeringRepository(session).get_calculation(calculation_id)
            if calc.method_id != TRAJECTORY_METHOD_ID:
                raise DrillingIntelligenceError("selected record is not a trajectory calculation")
            output = dict(calc.outputs or {})
            inputs = dict(calc.inputs or {})
            stations = list(inputs.get("stations") or [])
            self._stations = [dict(item) for item in stations]
            self._survey_run_id = str(inputs.get("survey_run_id") or "")
            self._supersedes_id = str(calc.id)
            self._reload_station_table()
            self.md_unit_combo.setCurrentText(str(output.get("md_unit") or "m"))
            self.north_combo.setCurrentText(str(inputs.get("north_reference") or "grid"))
            self.datum_input.setText(str(inputs.get("datum") or ""))
            self.vs_az_input.setText(
                ""
                if inputs.get("vertical_section_azimuth_deg") is None
                else str(inputs.get("vertical_section_azimuth_deg"))
            )
            run_index = self.run_combo.findData(self._survey_run_id)
            self.run_combo.setCurrentIndex(run_index if run_index >= 0 else 0)
            self.tie_tvd_input.clear()
            self.tie_northing_input.clear()
            self.tie_easting_input.clear()
            self.coordinate_reference_input.clear()
            tie = inputs.get("tie_in")
            if isinstance(tie, dict):
                self.tie_tvd_input.setText(str(tie.get("tvd", "")))
                self.tie_northing_input.setText(str(tie.get("northing", "")))
                self.tie_easting_input.setText(str(tie.get("easting", "")))
                self.coordinate_reference_input.setText(str(tie.get("coordinate_reference", "")))
            self._show_result_payload(output, calc.id, calc.provenance)
            self.status_label.setText(
                f"Opened persisted trajectory {calc.id} ({calc.status}); output shown exactly as saved. "
                "Run again to create a new revision."
            )
        except DrillingIntelligenceError as exc:
            self.status_label.setText(f"Saved result unavailable: {exc}")

    def _export_saved_calculation(self) -> None:
        calculation_id = str(self.history_combo.currentData() or "")
        if not calculation_id or self._workspace() is None:
            self.status_label.setText("Select a saved trajectory result to export.")
            return
        path, _selected = QFileDialog.getSaveFileName(
            self, "Export trajectory calculation", "trajectory-calculation.json", "JSON (*.json)"
        )
        if not path:
            return
        try:
            with self._workspace().database.read_only() as session:
                calc = EngineeringRepository(session).get_calculation(calculation_id)
            payload = {
                "id": calc.id,
                "well_id": calc.well_id,
                "method_id": calc.method_id,
                "method_version": calc.method_version,
                "status": str(calc.status),
                "created_at": calc.created_at.isoformat() if calc.created_at else None,
                "inputs": calc.inputs,
                "outputs": calc.outputs,
                "assumptions": calc.assumptions,
                "validation": calc.validation,
                "provenance": calc.provenance,
            }
            Path(path).write_text(
                json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            self.status_label.setText(f"Exported persisted calculation and lineage to {path}")
        except (DrillingIntelligenceError, OSError, TypeError, ValueError) as exc:
            self.status_label.setText(f"Export failed: {exc}")

    def _show_result_payload(
        self, result: dict[str, Any], calc_id: str, provenance: list[dict[str, Any]] | None = None
    ) -> None:
        stations = list(result.get("stations") or [])
        self.result_table.setRowCount(len(stations))
        is_absolute = result.get("coordinate_mode") == "ABSOLUTE"
        self.result_table.setHorizontalHeaderLabels(
            [
                "MD",
                "Inc (deg)",
                "Az (deg)",
                f"TVD ({result.get('md_unit', '')})",
                f"Northing {'absolute' if is_absolute else 'relative'} ({result.get('md_unit', '')})",
                f"Easting {'absolute' if is_absolute else 'relative'} ({result.get('md_unit', '')})",
                f"Closure ({result.get('md_unit', '')})",
                "DLS (deg/MD unit)",
                "DLS (deg/30 m)",
                "DLS (deg/100 ft)",
            ]
        )
        for row, station in enumerate(stations):
            values = (
                f"{station['md']:.3f}",
                f"{station['inclination_deg']:.2f}",
                f"{station['azimuth_deg']:.2f}",
                f"{station['tvd']:.3f}",
                f"{station['northing']:.3f}",
                f"{station['easting']:.3f}",
                f"{station['closure_distance']:.3f}",
                f"{station['dogleg_severity']:.4f}",
                f"{station['dogleg_severity_per_30m']:.4f}",
                f"{station['dogleg_severity_per_100ft']:.4f}",
            )
            for column, text in enumerate(values):
                self.result_table.setItem(row, column, QTableWidgetItem(text))
        self.plot.set_stations(stations, str(result.get("md_unit") or "m"))
        warnings = list(result.get("warnings") or [])
        assumptions = list(result.get("assumptions") or [])
        provenance = provenance or []
        lineage_rows: list[str] = []
        for item in provenance[:8]:
            facts = [
                f"{key}={item[key]}"
                for key in (
                    "survey_run_id",
                    "survey_station_id",
                    "document_version_id",
                    "source_reference",
                    "source_row_number",
                    "source_sha256",
                    "source_verified",
                    "input_differs_from_source",
                )
                if item.get(key) not in (None, "")
            ]
            lineage_rows.append(
                str(item.get("kind") or "source") + (": " + ", ".join(facts) if facts else "")
            )
        if len(provenance) > len(lineage_rows):
            lineage_rows.append(
                f"… {len(provenance) - len(lineage_rows)} additional provenance entries (see JSON export)"
            )
        lineage_text = (
            " Source lineage: " + "; ".join(lineage_rows)
            if lineage_rows
            else " No source lineage entries recorded."
        )
        self.result_lineage_label.setText(
            f"Persisted calculation {calc_id}; coordinate mode {result.get('coordinate_mode', 'unknown')} "
            f"({result.get('coordinate_reference', 'unknown')}). "
            + (
                "Warnings: " + "; ".join(str(value) for value in warnings)
                if warnings
                else "No calculation warnings."
            )
            + (
                " Assumptions: " + "; ".join(str(value) for value in assumptions)
                if assumptions
                else ""
            )
            + f" Qualification: {result.get('qualification_status', 'NOT_QUALIFIED')}."
            + lineage_text
        )
