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
from itertools import pairwise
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
from ..engineering.service import EngineeringService
from ..engineering.trajectory import (
    SUPPORTED_MD_UNITS,
    TRAJECTORY_METHOD_ID,
    TRAJECTORY_METHOD_VERSION,
    StationInput,
    minimum_curvature,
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
        draw_panel(half_w, mds, tvds, f"MD ({self._md_unit})", "TVD (m)", "Vertical section")


class TrajectoryPage(QWidget):
    """Survey station editor + minimum-curvature V1 workbench for one well."""

    def __init__(self, current_workspace: Any) -> None:
        super().__init__()
        self._workspace = current_workspace
        self._well_id: str = ""
        self._stations: list[dict[str, Any]] = []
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
        form.addRow("MD unit", self.md_unit_combo)
        form.addRow("North reference (assumption)", self.north_combo)
        form.addRow("Datum (assumption)", self.datum_input)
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

        self.status_label = QLabel("No calculation run yet.")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        splitter = QSplitter(Qt.Orientation.Vertical)
        self.result_table = QTableWidget(0, 8)
        self.result_table.setHorizontalHeaderLabels(
            [
                "MD",
                "Inc (deg)",
                "Az (deg)",
                "TVD",
                "Northing",
                "Easting",
                "Closure",
                "DLS (deg/unit)",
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
                self.run_combo.clear()
                self.run_combo.addItem("(manual stations)", "")
                for r in runs:
                    self.run_combo.addItem(
                        f"{r.run_label or r.id[:12]} — {r.survey_date} [{r.station_count} st]", r.id
                    )
        except DrillingIntelligenceError as exc:
            self.status_label.setText(f"Load failed: {exc}")

    def _well_changed(self, _index: int) -> None:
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
            stations = ops.list_survey_stations(survey_run_id=run_id, limit=5000)
            self._stations = [
                {
                    "md": float(s.md_value),
                    "inclination_deg": float(s.inclination_value),
                    "azimuth_deg": float(s.azimuth_value),
                    "md_unit": str(s.md_unit or "m"),
                    "source_reference": f"survey_run:{run_id}",
                }
                for s in stations
                if s.md_value is not None
                and s.inclination_value is not None
                and s.azimuth_value is not None
            ]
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
                self.station_table.setItem(row, col, QTableWidgetItem(str(st.get(key, ""))))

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
            stations.append(
                {
                    "md": values[0],
                    "inclination_deg": values[1],
                    "azimuth_deg": values[2],
                    "md_unit": self.md_unit_combo.currentText(),
                    "source_reference": "ui-editor",
                }
            )
        return stations

    def _add_station(self) -> None:
        row = self.station_table.rowCount()
        self.station_table.insertRow(row)
        last_md = 0.0
        if self._stations:
            last_md = float(self._stations[-1]["md"])
        self.station_table.setItem(row, 0, QTableWidgetItem(str(last_md + 100.0)))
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
                        "source_reference": f"csv:{path}#L{line_no}",
                    }
                )
            self._stations = stations
            if stations:
                self.md_unit_combo.setCurrentText(stations[0]["md_unit"])
            self._reload_station_table()
            self.status_label.setText(f"Imported {len(stations)} stations from {path}.")
        except (DrillingIntelligenceError, ValueError, IndexError) as exc:
            self.status_label.setText(f"CSV import failed: {exc}")

    def _validate(self) -> None:
        try:
            stations = [StationInput(**s) for s in self._read_station_table()]
        except (DrillingIntelligenceError, ValueError) as exc:
            self.status_label.setText(f"Cannot read stations: {exc}")
            return
        issues = validate_stations(stations)
        if issues:
            self.status_label.setText("Validation FAILED:\n- " + "\n- ".join(issues))
        else:
            self.status_label.setText(
                f"Validation OK: {len(stations)} stations, unit {stations[0].md_unit}."
            )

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
        except (DrillingIntelligenceError, ValueError) as exc:
            self.status_label.setText(f"Cannot read stations: {exc}")
            return
        try:
            svc = EngineeringService.for_workspace(self._workspace())
            calc, _created = svc.record_trajectory_calculation(
                well_id=self._well_id,
                stations=stations,
                north_reference=self.north_combo.currentText(),
                datum=self.datum_input.text().strip(),
                vertical_section_azimuth_deg=vs_az_value,
                created_by=actor,
            )
            # also compute in-memory for immediate display (same engine, same inputs)
            result = minimum_curvature(
                [StationInput(**s) for s in stations],
                north_reference=self.north_combo.currentText(),
                datum=self.datum_input.text().strip(),
                vertical_section_azimuth_deg=vs_az_value,
            )
            self._last_result = result
            self._show_result(result, calc.id)
            self.status_label.setText(
                f"Persisted calculation {calc.id[:12]} ({calc.method_id} v{calc.method_version}, "
                f"{calc.status}) — final TVD {result.final_tvd:.3f} {result.md_unit}, "
                f"closure {result.stations[-1].closure_distance:.3f} {result.md_unit}. "
                "Geometric result only — not a survey-uncertainty or anti-collision analysis."
            )
        except DrillingIntelligenceError as exc:
            self.status_label.setText(f"Calculation refused/failed: {exc}")

    def _show_result(self, result: Any, calc_id: str) -> None:
        stations = [vars(s) for s in result.stations]
        self.result_table.setRowCount(len(stations))
        for row, st in enumerate(stations):
            values = (
                f"{st['md']:.3f}",
                f"{st['inclination_deg']:.2f}",
                f"{st['azimuth_deg']:.2f}",
                f"{st['tvd']:.3f}",
                f"{st['northing']:.3f}",
                f"{st['easting']:.3f}",
                f"{st['closure_distance']:.3f}",
                f"{st['dogleg_severity']:.4f}",
            )
            for col, text in enumerate(values):
                self.result_table.setItem(row, col, QTableWidgetItem(text))
        self.plot.set_stations(stations, result.md_unit)
