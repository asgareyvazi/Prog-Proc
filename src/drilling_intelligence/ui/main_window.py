"""Desktop Review Workbench and Program/Procedure authoring window.

The window is deliberately a presentation surface.  It receives ``DomainReview`` values from
``ReviewController`` and does not query the database, inspect source files, or calculate engineering
values.  A small QThread worker keeps review loading and optional citation auditing off the GUI event
loop.

``navigation_mode="focused"`` exposes only the approved Prog-Proc v1 authoring shell; every page is
still constructed so out-of-scope modules remain importable and testable, but their navigation rows
are hidden.  Direct construction defaults to ``"full"`` to preserve the historical workbench.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QModelIndex,
    QSignalBlocker,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.errors import (
    ConfigurationError,
    DrillingIntelligenceError,
    ValidationError,
    WorkspaceError,
)
from ..database.integrity import KnowledgeIntegrityError
from ..operations.ddr_comparison import (
    compare_ddr_revisions,
    ddr_comparison_export_payload,
    redact_ddr_comparison_source_paths,
    write_ddr_comparison_export,
)
from ..reporting.exhibits import exhibits_from_comparison
from ..reporting.html import write_report_html
from ..review import (
    DomainReview,
    ReviewAction,
    ReviewActionRequest,
    ReviewActionResult,
    ReviewConflict,
    ReviewRecord,
)
from .chart import ExhibitChart
from .controller import NptRollupResult, ReviewController, WellChoice
from .models import (
    MappingTableModel,
    ReviewRecordFilterProxy,
    ReviewRecordsModel,
    TableColumn,
)
from .worker import (
    CalculationWorker,
    ComparisonWorker,
    DdrWorker,
    DecisionWorker,
    IntakeWorker,
    ReportAuditWorker,
    ReportWorker,
    ReviewActionWorker,
    ReviewWorker,
    WorkerError,
)

_NAVIGATION = (
    "Overview",
    "Well Workspace",
    "Intake",
    "Program Builder",
    "Procedure Builder",
    "Template Library",
    "Source Extraction",
    "Batch DDR Import",
    "DDR Candidates",
    "Survey Import",
    "Trajectory",
    "Mud Engineering",
    "Mud Program & Hydraulics",
    "Daily DDR",
    "Operations & NPT",
    "Engineering Modules",
    "Planning & Offsets",
    "Analytics",
    "Document Center",
    "Search",
    "AI Copilot",
    "Import & Export",
    "Decision",
    "Comparison",
    "Report",
    "Sections",
    "Plan vs Actual",
    "Records",
    "Evidence",
    "Conflicts",
    "Relations",
    "Calculations",
    "History",
)

#: The default Prog-Proc v1 shell.  Out-of-scope pages remain built and
#: importable, but their navigation rows are not exposed to the user.  This is
#: the focused mode requested by the Phase 0 production-readiness audit
#: (B-003 / PR #6); direct ``MainWindow`` construction keeps the historical
#: full workbench so existing tests and callers are not silently rewritten.
FOCUSED_NAVIGATION_MODE = "focused"
FULL_NAVIGATION_MODE = "full"
DEFAULT_NAVIGATION_MODE = "full"

FOCUSED_NAVIGATION = (
    "Well Workspace",
    "Intake",
    "Document Center",
    "Source Extraction",
    "Program Builder",
    "Procedure Builder",
    "Template Library",
    "Import & Export",
    "Evidence",
    "History",
)

_NAVIGATION_MODES = (FOCUSED_NAVIGATION_MODE, FULL_NAVIGATION_MODE)


def _navigation_labels_for_mode(mode: str) -> tuple[str, ...]:
    """Return the labels a mode may show, without importing Qt at module scope."""
    if mode == FOCUSED_NAVIGATION_MODE:
        return FOCUSED_NAVIGATION
    if mode == FULL_NAVIGATION_MODE:
        return _NAVIGATION
    raise ValueError(f"unknown navigation mode: {mode!r}; expected one of {_NAVIGATION_MODES}")


def _sequence_preview(value: Any, *, limit: int = 250) -> str:
    if not isinstance(value, Sequence) or isinstance(value, str | bytes):
        return "unavailable"
    prefix = list(value[:limit])
    suffix = f" … ({len(value)} total)" if len(value) > limit else ""
    return f"{prefix}{suffix}"


def _value_text(value: Any) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, indent=2, sort_keys=True, default=str, ensure_ascii=False)
    return str(value)


def _add_tree_value(parent: QTreeWidgetItem, key: str, value: Any) -> None:
    if isinstance(value, Mapping):
        item = QTreeWidgetItem(parent, [str(key), ""])
        for child_key, child_value in value.items():
            _add_tree_value(item, str(child_key), child_value)
        return
    if isinstance(value, (list, tuple)):
        item = QTreeWidgetItem(parent, [str(key), ""])
        for index, child_value in enumerate(value):
            _add_tree_value(item, str(index), child_value)
        return
    QTreeWidgetItem(parent, [str(key), _value_text(value)])


def _fill_tree(tree: QTreeWidget, payload: Mapping[str, Any] | None) -> None:
    tree.clear()
    if not payload:
        QTreeWidgetItem(tree.invisibleRootItem(), ["", "No detail selected."])
        return
    root = tree.invisibleRootItem()
    for key, value in payload.items():
        _add_tree_value(root, str(key), value)
    tree.expandToDepth(1)


def _configure_table(table: QTableView, model: Any) -> None:
    table.setModel(model)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setAlternatingRowColors(True)
    table.setSortingEnabled(True)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    for column, definition in enumerate(getattr(model, "columns", ())):
        table.setColumnWidth(column, definition.width)


# Every QThread attribute created in MainWindow.__init__. closeEvent must wait
# for all of them. Omitting the decision or comparison thread deletes a live
# child QThread when the window is destroyed.
_WORKER_THREAD_ATTRS = (
    "_review_thread",
    "_decision_thread",
    "_comparison_thread",
    "_report_thread",
    "_report_audit_thread",
    "_action_thread",
    "_calculation_thread",
    "_intake_thread",
    "_ddr_thread",
)


class MainWindow(QMainWindow):
    """The first read-only desktop consumer of the Domain Review contract."""

    intake_operation_finished = Signal()
    ddr_operation_finished = Signal()

    def __init__(
        self,
        controller: ReviewController | None = None,
        *,
        startup_workspace: str = "",
        startup_well: str = "",
        config_path: str = "",
        navigation_mode: str = DEFAULT_NAVIGATION_MODE,
    ) -> None:
        if navigation_mode not in _NAVIGATION_MODES:
            raise ValueError(
                f"unknown navigation mode: {navigation_mode!r}; expected one of {_NAVIGATION_MODES}"
            )
        super().__init__()
        self._navigation_mode = navigation_mode
        self.controller = controller or ReviewController()
        self._review: DomainReview | None = None
        self._section_render_pending = False
        self._well_choices: tuple[WellChoice, ...] = ()
        self._review_thread: QThread | None = None
        self._review_worker: ReviewWorker | None = None
        self._decision_thread: QThread | None = None
        self._decision_worker: DecisionWorker | None = None
        self._comparison_thread: QThread | None = None
        self._comparison_worker: ComparisonWorker | None = None
        self._report_thread: QThread | None = None
        self._report_audit_thread: QThread | None = None
        self._report_audit_worker: ReportAuditWorker | None = None
        self._worker_destroyed_events: dict[str, threading.Event] = {}
        self._report_audit: dict | None = None
        self._report_audit_generation = 0
        self._report_audit_identity = ""
        self._report_worker: ReportWorker | None = None
        self._comparison_exhibits: dict[str, dict] = {}
        self._report_payload: dict | None = None
        self._report_exhibits: dict[str, dict] = {}
        self._action_thread: QThread | None = None
        self._action_worker: ReviewActionWorker | None = None
        self._calculation_thread: QThread | None = None
        self._calculation_worker: CalculationWorker | None = None
        self._intake_thread: QThread | None = None
        self._intake_worker = None
        self._active_intake_operation = ""
        self._pending_intake_refresh = False
        self._selected_intake_id = ""
        self._intake_status_by_id: dict[str, str] = {}
        self._ddr_thread: QThread | None = None
        self._ddr_new_draft_mode = False
        self._ddr_worker: DdrWorker | None = None
        self._active_ddr_operation = ""
        self._pending_ddr_refresh = False
        self._selected_ddr_id = ""
        self._global_busy = False
        self._closing = False
        self._selected_ddr_record: dict[str, Any] | None = None
        self._ddr_comparison_export_payload: dict[str, Any] | None = None
        self._ddr_records_by_id: dict[str, dict[str, Any]] = {}
        self._selected_record: ReviewRecord | None = None
        self._record_actions: tuple[ReviewAction, ...] = ()
        self._selected_conflict: ReviewConflict | None = None
        self._conflict_actions: tuple[ReviewAction, ...] = ()
        self._selected_source_path = ""
        self._config_path = config_path
        self._startup_workspace = startup_workspace
        self._startup_well = startup_well
        self._worker_join_timeout_ms = 10_000

        self.setWindowTitle("Prog-Proc — Review Workbench")
        self.resize(1500, 900)
        self._build_ui()
        self._set_busy(False)
        self._set_status("Open a workspace to begin.")
        if startup_workspace:
            QTimer.singleShot(0, self._open_startup_workspace)

    # -- construction -----------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget(self)
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        controls = QHBoxLayout()
        self.open_button = QPushButton("Open workspace…")
        self.open_button.clicked.connect(self.choose_workspace)
        controls.addWidget(self.open_button)
        self.workspace_label = QLabel("No workspace open")
        self.workspace_label.setObjectName("workspaceLabel")
        controls.addWidget(self.workspace_label, 1)

        controls.addWidget(QLabel("Well"))
        self.well_combo = QComboBox()
        self.well_combo.setMinimumWidth(280)
        self.well_combo.currentIndexChanged.connect(self._well_changed)
        controls.addWidget(self.well_combo)

        controls.addWidget(QLabel("Review"))
        self.lifecycle_combo = QComboBox()
        self.lifecycle_combo.addItem("Current", "current")
        self.lifecycle_combo.addItem("History", "history")
        self.lifecycle_combo.currentIndexChanged.connect(self._lifecycle_changed)
        controls.addWidget(self.lifecycle_combo)

        self.load_button = QPushButton("Load review")
        self.load_button.clicked.connect(self._load_current_review)
        controls.addWidget(self.load_button)
        self.verify_button = QPushButton("Verify citations")
        self.verify_button.setToolTip(
            "Re-read recorded source-file citations through CitationAuditor"
        )
        self.verify_button.clicked.connect(self._verify_citations_from_button)
        controls.addWidget(self.verify_button)
        root.addLayout(controls)

        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self.banner.setFrameShape(QFrame.Shape.StyledPanel)
        self.banner.setVisible(False)
        root.addWidget(self.banner)

        body = QSplitter(Qt.Orientation.Horizontal)
        self.navigation = QListWidget()
        self.navigation.setMaximumWidth(180)
        self.navigation.setMinimumWidth(150)
        visible_labels = _navigation_labels_for_mode(self._navigation_mode)
        for name in visible_labels:
            item = QListWidgetItem(name)
            # Focused mode is a subset, not a renumbering: keep the real page
            # index on the item so all existing page-refresh hooks stay correct.
            item.setData(Qt.ItemDataRole.UserRole, _NAVIGATION.index(name))
            self.navigation.addItem(item)
        self.navigation.currentRowChanged.connect(self._navigation_changed)
        body.addWidget(self.navigation)

        self.pages = QStackedWidget()
        self._build_pages()
        body.addWidget(self.pages)
        body.setStretchFactor(1, 1)
        root.addWidget(body, 1)

        self.status_label = QLabel()
        self.status_label.setObjectName("statusLabel")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        self.setCentralWidget(central)
        self.navigation.setCurrentRow(0)
        from .design_system import apply_design_system

        apply_design_system(self)

    def _build_pages(self) -> None:
        self._build_overview_page()
        self._build_well_workspace_page()
        self._build_intake_page()
        self._build_program_builder_page()
        self._build_procedure_builder_page()
        self._build_template_library_page()
        self._build_source_extraction_page()
        self._build_batch_import_page()
        self._build_ddr_candidates_page()
        self._build_survey_import_page()
        self._build_trajectory_page()
        self._build_mud_engineering_page()
        self._build_engineering_design_page()
        self._build_ddr_page()
        self._build_operations_page()
        self._build_engineering_modules_page()
        self._build_planning_page()
        self._build_analytics_page()
        self._build_document_center_page()
        self._build_search_page()
        self._build_copilot_page()
        self._build_importexport_page()
        self._build_decision_page()
        self._build_comparison_page()
        self._build_report_page()
        self._build_sections_page()
        self._build_plan_page()
        self._build_records_page()
        self._build_evidence_page()
        self._build_conflicts_page()
        self._build_relations_page()
        self._build_calculations_page()
        self._build_history_page()

    def _new_table(self, columns: Sequence[TableColumn]) -> tuple[QTableView, MappingTableModel]:
        table = QTableView()
        model = MappingTableModel(columns, parent=table)
        _configure_table(table, model)
        return table, model

    def _current_workspace(self) -> Any:
        return self.controller.workspace

    def _build_program_builder_page(self) -> None:
        from .authoring_pages import ProgramBuilderPage

        self.program_builder_page = ProgramBuilderPage(self._current_workspace)
        self.pages.addWidget(self.program_builder_page)

    def _build_procedure_builder_page(self) -> None:
        from .authoring_pages import ProcedureBuilderPage

        self.procedure_builder_page = ProcedureBuilderPage(self._current_workspace)
        self.pages.addWidget(self.procedure_builder_page)

    def _build_overview_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        identity = QGroupBox("Identity")
        form = QFormLayout(identity)
        self.overview_identity: dict[str, QLabel] = {}
        for key, title in (
            ("well", "Well"),
            ("well_id", "Well ID"),
            ("field", "Field"),
            ("project", "Project"),
            ("company", "Company"),
            ("schema", "Schema"),
        ):
            label = QLabel("—")
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.overview_identity[key] = label
            form.addRow(title, label)
        layout.addWidget(identity)

        # -- operational dashboard (Phase 1.1) --------------------------------
        dashboard = QGroupBox("Operational Dashboard")
        dash = QFormLayout(dashboard)
        well_row = QHBoxLayout()
        self.dashboard_well_combo = QComboBox()
        self.dashboard_well_combo.currentIndexChanged.connect(self._dashboard_well_changed)
        well_row.addWidget(self.dashboard_well_combo, 1)
        dash.addRow("Active well", well_row)
        self.dashboard_kpis: dict[str, QLabel] = {}
        demo_row = QHBoxLayout()
        self.demo_button = QPushButton("New SYNTHETIC demo workspace…")
        self.demo_button.setToolTip(
            "Creates a demo workspace whose every record is labelled SYNTHETIC - not real data."
        )
        self.demo_button.clicked.connect(self._create_demo_workspace)
        demo_row.addWidget(self.demo_button)
        demo_row.addStretch(1)
        dash.addRow("Demo", demo_row)
        for key, title in (
            ("latest_ddr", "Latest DDR"),
            ("drilling_status", "Drilling status"),
            ("open_npt", "Open operational NPT"),
            ("awaiting_npt_review", "NPT awaiting review"),
            ("unknown_npt", "NPT lifecycle unknown"),
            ("ddr_count", "DDR reports"),
            ("programs", "Program revisions"),
            ("procedures", "Procedures (LINKED/STALE)"),
            ("survey", "Survey runs"),
            ("sections", "Hole sections"),
        ):
            label = QLabel("—")
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.dashboard_kpis[key] = label
            dash.addRow(title, label)
        layout.addWidget(dashboard)

        self.overview_counts = QLabel("No review loaded.")
        self.overview_counts.setWordWrap(True)
        layout.addWidget(self.overview_counts)
        self.observations_table, self.observations_model = self._new_table(
            (TableColumn("key", "Observation", 260), TableColumn("value", "Value", 420))
        )
        layout.addWidget(self.observations_table, 1)
        self.pages.addWidget(page)

    def _refresh_dashboard(self) -> None:
        """Render the operational dashboard from controller.dashboard_summary().

        Missing data renders as "—" — the dashboard never invents values.
        """
        if self.controller.workspace is None:
            for label in self.dashboard_kpis.values():
                label.setText("—")
            return
        try:
            current = self.dashboard_well_combo.currentData()
            summary = self.controller.dashboard_summary(str(current or ""))
        except Exception:  # noqa: BLE001 - dashboard must never break the window
            for label in self.dashboard_kpis.values():
                label.setText("unavailable")
            return
        # repopulate the well selector without retriggering the handler
        with QSignalBlocker(self.dashboard_well_combo):
            self.dashboard_well_combo.clear()
            for w in summary.get("wells", []):
                label = f"{w.get('name', '?')}"
                if w.get("field_name"):
                    label += f"  ({w['field_name']})"
                self.dashboard_well_combo.addItem(label, w.get("well_id"))
            idx = self.dashboard_well_combo.findData(summary.get("active_well_id"))
            if idx >= 0:
                self.dashboard_well_combo.setCurrentIndex(idx)
        k = self.dashboard_kpis
        ddr = summary.get("latest_ddr")
        if ddr:
            k["latest_ddr"].setText(
                f"{ddr.get('report_number') or ddr.get('id', '?')} — {ddr.get('report_date', '?')} ({ddr.get('status', '?')})"
            )
            k["drilling_status"].setText(str(ddr.get("status") or "—"))
        else:
            k["latest_ddr"].setText("—")
            k["drilling_status"].setText("no DDR yet")
        k["open_npt"].setText(str(summary.get("open_npt_count", 0)))
        k["awaiting_npt_review"].setText(str(summary.get("awaiting_review_npt_count", 0)))
        k["unknown_npt"].setText(str(summary.get("unknown_npt_lifecycle_count", 0)))
        k["ddr_count"].setText(str(summary.get("ddr_count", 0)))
        programs = summary.get("programs", [])
        k["programs"].setText(
            "; ".join(f"{p['title']} rev {p['revision']} [{p['status']}]" for p in programs)
            if programs
            else "—"
        )
        procs = summary.get("procedures", [])
        linked = sum(1 for p in procs if p["link"] == "LINKED")
        stale = sum(1 for p in procs if p["link"] == "STALE")
        k["procedures"].setText(
            f"{len(procs)} total — {linked} LINKED, {stale} STALE" if procs else "—"
        )
        runs = summary.get("survey_runs", [])
        k["survey"].setText(str(len(runs)) if runs else "—")
        sections = summary.get("sections", [])
        k["sections"].setText(str(len(sections)) if sections else "—")

    def _create_demo_workspace(self) -> None:
        """Create and open a clearly-labelled SYNTHETIC demo workspace."""
        directory = QFileDialog.getExistingDirectory(
            self, "Choose a folder for the SYNTHETIC demo workspace"
        )
        if not directory:
            return
        try:
            result = self.controller.create_demo_workspace(directory)
        except Exception as exc:  # noqa: BLE001 - surfaced, not swallowed
            self._show_exception("demo workspace", exc)
            return
        from pathlib import Path as _Path

        self._config_path = str(_Path(result["root"]) / "settings.toml")
        if self.open_workspace_path(result["workspace"], well_reference=result["well_id"]):
            self._set_status(
                "Opened SYNTHETIC demo workspace (all records labelled synthetic - not real data)."
            )

    def _dashboard_well_changed(self, _index: int) -> None:
        self._refresh_dashboard()

    def _engineering_summary(self) -> str:
        """Source-backed engineering counts for the overview dashboard (read-only)."""
        workspace = self.controller.workspace
        if workspace is None:
            return ""
        try:
            from ..engineering.authoring import EngineeringAuthoringService
            from ..engineering.repository import EngineeringRepository

            with workspace.database.read_only() as session:
                repo = EngineeringRepository(session)
                service = EngineeringAuthoringService(session)
                programs = repo.list_programs()
                procedures = repo.list_procedures()
                linked = sum(
                    1
                    for proc in procedures
                    if service.procedure_program_link(proc.id)["link_status"] == "LINKED"
                )
                stale = sum(
                    1
                    for proc in procedures
                    if service.procedure_program_link(proc.id)["link_status"] == "STALE"
                )
            return (
                f"Programs: {len(programs)}   ·   Procedures: {len(procedures)}   ·   "
                f"Links LINKED: {linked} / STALE: {stale}"
            )
        except Exception:  # noqa: BLE001 - dashboard must never break the review view
            return ""

    def _build_well_workspace_page(self) -> None:
        """Phase 1.2: one well, all its sections and linked engineering records."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            QLabel(
                "The well workspace groups every engineering record under one well identity. "
                "Missing data is shown as —, never invented."
            )
        )
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Well"))
        self.well_workspace_combo = QComboBox()
        self.well_workspace_combo.currentIndexChanged.connect(self._well_workspace_changed)
        controls.addWidget(self.well_workspace_combo, 1)
        self.well_workspace_refresh = QPushButton("Refresh")
        self.well_workspace_refresh.clicked.connect(self._refresh_well_workspace)
        controls.addWidget(self.well_workspace_refresh)
        layout.addLayout(controls)

        sections_box = QGroupBox("Hole sections")
        sections_layout = QVBoxLayout(sections_box)
        self.well_sections_table, self.well_sections_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("sequence", "Seq", 50),
                    ("name", "Section", 200),
                    ("hole_size", "Hole size", 90),
                    ("interval", "As-drilled interval", 150),
                    ("casing_program", "Casing program", 200),
                )
            )
        )
        sections_layout.addWidget(self.well_sections_table)
        layout.addWidget(sections_box)

        links_box = QGroupBox("Linked engineering records")
        links_layout = QFormLayout(links_box)
        self.well_links: dict[str, QLabel] = {}
        for key, title in (
            ("programs", "Programs"),
            ("procedures", "Procedures"),
            ("ddrs", "Daily DDRs"),
            ("npt", "Open NPT"),
            ("npt_review", "NPT awaiting review"),
            ("npt_unknown", "NPT lifecycle unknown"),
            ("surveys", "Survey runs"),
        ):
            label = QLabel("—")
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.well_links[key] = label
            links_layout.addRow(title, label)
        layout.addWidget(links_box)

        conn_box = QGroupBox("Module connections (read from registry rows)")
        conn_layout = QVBoxLayout(conn_box)
        self.well_connections_table, self.well_connections_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("from", "From", 120),
                    ("to", "To", 120),
                    ("relation", "Relation", 420),
                    ("status", "Status", 140),
                )
            )
        )
        conn_layout.addWidget(self.well_connections_table)
        layout.addWidget(conn_box)
        self.pages.addWidget(page)

    def _well_workspace_changed(self, _index: int) -> None:
        self._refresh_well_workspace()

    def _refresh_well_workspace(self) -> None:
        """Render the well workspace from controller.dashboard_summary()."""
        if self.controller.workspace is None:
            return
        try:
            current = self.well_workspace_combo.currentData()
            summary = self.controller.dashboard_summary(str(current or ""))
        except Exception:  # noqa: BLE001 - page must never break the window
            return
        with QSignalBlocker(self.well_workspace_combo):
            self.well_workspace_combo.clear()
            for w in summary.get("wells", []):
                label = str(w.get("name") or "?")
                if w.get("field_name"):
                    label += f"  ({w['field_name']})"
                self.well_workspace_combo.addItem(label, w.get("well_id"))
            idx = self.well_workspace_combo.findData(summary.get("active_well_id"))
            if idx >= 0:
                self.well_workspace_combo.setCurrentIndex(idx)
        rows = []
        for sec in summary.get("sections", []):
            top, bottom = sec.get("top"), sec.get("bottom")
            interval = "—"
            if top and bottom:
                interval = f"{top[0]} – {bottom[0]} {bottom[1]}"
            elif top:
                interval = f"from {top[0]} {top[1]}"
            rows.append(
                {
                    "sequence": sec.get("sequence"),
                    "name": sec.get("name"),
                    "hole_size": (
                        f"{sec['hole_size_in']} in" if sec.get("hole_size_in") is not None else "—"
                    ),
                    "interval": interval,
                    "casing_program": sec.get("casing_program") or "—",
                }
            )
        self.well_sections_model.set_rows(rows)
        programs = summary.get("programs", [])
        self.well_links["programs"].setText(
            "; ".join(f"{p['title']} rev {p['revision']} [{p['status']}]" for p in programs)
            if programs
            else "—"
        )
        procs = summary.get("procedures", [])
        self.well_links["procedures"].setText(
            "; ".join(f"{p['title']} rev {p['revision']} [{p['link']}]" for p in procs)
            if procs
            else "—"
        )
        ddr = summary.get("latest_ddr")
        ddr_count = summary.get("ddr_count", 0)
        self.well_links["ddrs"].setText(
            (
                f"{ddr.get('report_number') or ddr.get('id')} — {ddr.get('report_date')} ({ddr.get('status')}); {ddr_count} total"
            )
            if ddr
            else f"{ddr_count} reports"
            if ddr_count
            else "—"
        )
        self.well_links["npt"].setText(str(summary.get("open_npt_count", 0)))
        self.well_links["npt_review"].setText(str(summary.get("awaiting_review_npt_count", 0)))
        self.well_links["npt_unknown"].setText(str(summary.get("unknown_npt_lifecycle_count", 0)))
        runs = summary.get("survey_runs", [])
        self.well_links["surveys"].setText(
            "; ".join(
                f"{r.get('run_label') or r.get('id', '')[:12]} ({r.get('station_count', '?')} st)"
                for r in runs
            )
            if runs
            else "—"
        )
        try:
            connections = self.controller.module_connections(summary.get("active_well_id") or "")
            self.well_connections_model.set_rows(connections.get("connections", []))
        except Exception:  # noqa: BLE001 - panel degrades, never crashes the page
            self.well_connections_model.set_rows([])

    def _build_intake_page(self) -> None:
        """Persistent local file queue with a non-writing deterministic preview."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            QLabel(
                "Intake stores file references and SHA-256 only. Preview is transient. Registration is "
                "a separate reviewed, actor/reason-attributed DocumentRegistry action; it never promotes facts."
            )
        )
        controls = QHBoxLayout()
        self.intake_add_button = QPushButton("Add files…")
        self.intake_add_button.clicked.connect(self._choose_intake_files)
        controls.addWidget(self.intake_add_button)
        self.intake_refresh_button = QPushButton("Refresh queue")
        self.intake_refresh_button.clicked.connect(self._refresh_intake_queue)
        controls.addWidget(self.intake_refresh_button)
        controls.addWidget(QLabel("Reviewer"))
        self.intake_actor_input = QLineEdit()
        self.intake_actor_input.setPlaceholderText("Required actor")
        controls.addWidget(self.intake_actor_input, 1)
        controls.addWidget(QLabel("Reason"))
        self.intake_reason_input = QLineEdit()
        self.intake_reason_input.setPlaceholderText("Required disposition reason")
        controls.addWidget(self.intake_reason_input, 2)
        layout.addLayout(controls)
        actions = QHBoxLayout()
        self.intake_preview_button = QPushButton("Preview selected")
        self.intake_preview_button.clicked.connect(self._preview_selected_intake)
        actions.addWidget(self.intake_preview_button)
        self.intake_review_button = QPushButton("Mark reviewed")
        self.intake_review_button.clicked.connect(self._mark_intake_reviewed)
        actions.addWidget(self.intake_review_button)
        self.intake_reject_button = QPushButton("Reject")
        self.intake_reject_button.clicked.connect(self._reject_selected_intake)
        actions.addWidget(self.intake_reject_button)
        self.intake_register_button = QPushButton("Register reviewed source")
        self.intake_register_button.clicked.connect(self._register_selected_intake)
        actions.addWidget(self.intake_register_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        self.intake_table = QTableWidget(0, 6)
        self.intake_table.setHorizontalHeaderLabels(
            ["File", "Type", "Bytes", "SHA-256", "Status", "Queued by"]
        )
        self.intake_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.intake_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.intake_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.intake_table.horizontalHeader().setStretchLastSection(True)
        self.intake_table.itemSelectionChanged.connect(self._intake_selection_changed)
        layout.addWidget(self.intake_table, 2)
        self.intake_preview_tree = QTreeWidget()
        self.intake_preview_tree.setHeaderLabels(["Preview", "Value"])
        layout.addWidget(self.intake_preview_tree, 2)
        self.pages.addWidget(page)

    def _build_template_library_page(self) -> None:
        from .authoring_pages import TemplateLibraryPage

        self.template_library_page = TemplateLibraryPage(self._current_workspace)
        self.pages.addWidget(self.template_library_page)

    def _build_source_extraction_page(self) -> None:
        from .authoring_pages import SourceExtractionPage

        self.source_extraction_page = SourceExtractionPage(self._current_workspace)
        self.pages.addWidget(self.source_extraction_page)

    def _build_batch_import_page(self) -> None:
        from .batch_import_page import BatchImportPage

        self.batch_import_page = BatchImportPage(self._current_workspace)
        self.pages.addWidget(self.batch_import_page)

    def _build_ddr_candidates_page(self) -> None:
        from .ddr_candidates_page import DdrCandidatesPage

        self.ddr_candidates_page = DdrCandidatesPage(self._current_workspace)
        self.pages.addWidget(self.ddr_candidates_page)

    def _build_survey_import_page(self) -> None:
        # Lazy import: keeps this module importable under mocked-Qt test harnesses.
        from .survey_page import SurveyImportPage

        self.survey_import_page = SurveyImportPage(self._current_workspace)
        self.pages.addWidget(self.survey_import_page)

    def _build_trajectory_page(self) -> None:
        from .trajectory_page import TrajectoryPage

        self.trajectory_page = TrajectoryPage(self._current_workspace)
        self.pages.addWidget(self.trajectory_page)

    def _build_mud_engineering_page(self) -> None:
        from .mud_page import MudEngineeringPage

        self.mud_engineering_page = MudEngineeringPage(self._current_workspace)
        self.pages.addWidget(self.mud_engineering_page)

    def _build_engineering_design_page(self) -> None:
        from .engineering_design_page import EngineeringDesignPage

        self.engineering_design_page = EngineeringDesignPage(self._current_workspace)
        self.pages.addWidget(self.engineering_design_page)

    def _build_ddr_page(self) -> None:
        """Manual daily-report authoring linked to candidate operational activities."""
        page = QWidget()
        layout = QVBoxLayout(page)
        intro = QLabel(
            "Author a dated daily report for the selected well. Draft edits are audited and "
            "optimistically version-checked. Submission creates CANDIDATE operations only; "
            "confirmation remains a separate human review action. Source-derived reports are read-only here."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        identity = QHBoxLayout()
        identity.addWidget(QLabel("Author / reviewer"))
        self.ddr_actor_input = QLineEdit()
        self.ddr_actor_input.setPlaceholderText("Required actor")
        identity.addWidget(self.ddr_actor_input, 1)
        identity.addWidget(QLabel("Reason"))
        self.ddr_reason_input = QLineEdit()
        self.ddr_reason_input.setPlaceholderText("Required audit reason")
        identity.addWidget(self.ddr_reason_input, 2)
        layout.addLayout(identity)

        content = QSplitter(Qt.Orientation.Horizontal)
        self.ddr_table = QTableWidget(0, 6)
        self.ddr_table.setHorizontalHeaderLabels(
            ["Date", "Report #", "Shift", "Revision", "Review", "Authoring"]
        )
        self.ddr_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ddr_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.ddr_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.ddr_table.horizontalHeader().setStretchLastSection(True)
        self.ddr_table.itemSelectionChanged.connect(self._ddr_selection_changed)
        content.addWidget(self.ddr_table)

        editor = QWidget()
        editor_layout = QVBoxLayout(editor)
        form = QFormLayout()
        self.ddr_date_input = QLineEdit()
        self.ddr_date_input.setPlaceholderText("YYYY-MM-DD; report day, not file time")
        form.addRow("Report date", self.ddr_date_input)
        self.ddr_number_input = QLineEdit()
        form.addRow("Report number", self.ddr_number_input)
        self.ddr_shift_input = QLineEdit()
        form.addRow("Shift", self.ddr_shift_input)
        editor_layout.addLayout(form)
        editor_layout.addWidget(QLabel("Daily summary (source wording)"))
        self.ddr_summary_input = QTextEdit()
        self.ddr_summary_input.setMaximumHeight(110)
        editor_layout.addWidget(self.ddr_summary_input)

        activities = QGroupBox("Activities — each submitted row becomes a candidate WellOperation")
        activity_layout = QVBoxLayout(activities)
        activity_actions = QHBoxLayout()
        self.ddr_add_activity_button = QPushButton("Add activity")
        self.ddr_add_activity_button.clicked.connect(self._ddr_add_activity_row)
        activity_actions.addWidget(self.ddr_add_activity_button)
        self.ddr_remove_activity_button = QPushButton("Remove selected")
        self.ddr_remove_activity_button.clicked.connect(self._ddr_remove_activity_row)
        activity_actions.addWidget(self.ddr_remove_activity_button)
        activity_actions.addStretch(1)
        activity_layout.addLayout(activity_actions)
        self.ddr_activities_table = QTableWidget(0, 4)
        self.ddr_activities_table.setHorizontalHeaderLabels(
            ["Registered operation type", "Activity label", "Description", "Period as written"]
        )
        self.ddr_activities_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.ddr_activities_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.ddr_activities_table.horizontalHeader().setStretchLastSection(True)
        activity_layout.addWidget(self.ddr_activities_table)
        editor_layout.addWidget(activities, 1)

        buttons = QHBoxLayout()
        self.ddr_new_button = QPushButton("New draft")
        self.ddr_new_button.clicked.connect(self._ddr_toggle_new_draft)
        buttons.addWidget(self.ddr_new_button)
        self.ddr_create_button = QPushButton("Create draft")
        self.ddr_create_button.clicked.connect(self._ddr_create_draft)
        buttons.addWidget(self.ddr_create_button)
        self.ddr_save_button = QPushButton("Save draft")
        self.ddr_save_button.clicked.connect(self._ddr_save_draft)
        buttons.addWidget(self.ddr_save_button)
        self.ddr_submit_button = QPushButton("Submit for review")
        self.ddr_submit_button.clicked.connect(self._ddr_submit)
        buttons.addWidget(self.ddr_submit_button)
        self.ddr_revision_button = QPushButton("Start new revision")
        self.ddr_revision_button.clicked.connect(self._ddr_create_revision)
        buttons.addWidget(self.ddr_revision_button)
        self.ddr_compare_button = QPushButton("Compare with prior revision")
        self.ddr_compare_button.clicked.connect(self._ddr_compare_selected_revision)
        buttons.addWidget(self.ddr_compare_button)
        self.ddr_compare_export_button = QPushButton("Export comparison")
        self.ddr_compare_export_button.setEnabled(False)
        self.ddr_compare_export_button.clicked.connect(self._ddr_export_comparison_dialog)
        buttons.addWidget(self.ddr_compare_export_button)
        self.ddr_refresh_button = QPushButton("Refresh")
        self.ddr_refresh_button.clicked.connect(self._refresh_ddr_reports)
        buttons.addWidget(self.ddr_refresh_button)
        editor_layout.addLayout(buttons)
        editor_layout.addWidget(QLabel("Revision comparison and authored provenance"))
        self.ddr_compare_tree = QTreeWidget()
        self.ddr_compare_tree.setHeaderLabels(["Field / provenance", "Recorded value"])
        self.ddr_compare_tree.setMaximumHeight(190)
        editor_layout.addWidget(self.ddr_compare_tree)
        content.addWidget(editor)
        content.setStretchFactor(1, 2)
        layout.addWidget(content, 1)
        self.pages.addWidget(page)

    def _build_operations_page(self) -> None:
        """Phase 4: operations, NPT events and the V1 npt.hours_rollup for one well."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            QLabel(
                "Operational view for one well: confirmed/promoted operations, NPT events as "
                "stored, and the latest recorded npt.hours_rollup V1 calculation. The roll-up "
                "is read from the calculation record, never recomputed here."
            )
        )
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Well"))
        self.ops_well_combo = QComboBox()
        self.ops_well_combo.currentIndexChanged.connect(self._operations_well_changed)
        controls.addWidget(self.ops_well_combo, 1)
        self.ops_refresh_button = QPushButton("Refresh")
        self.ops_refresh_button.clicked.connect(self._refresh_operations)
        controls.addWidget(self.ops_refresh_button)
        layout.addLayout(controls)

        self.ops_rollup_label = QLabel("NPT roll-up: —")
        self.ops_rollup_label.setWordWrap(True)
        layout.addWidget(self.ops_rollup_label)
        self.ops_problems_label = QLabel("Problems: —")
        layout.addWidget(self.ops_problems_label)

        ops_box = QGroupBox("Well operations")
        ops_layout = QVBoxLayout(ops_box)
        self.ops_table, self.ops_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("operation_type", "Type", 140),
                    ("label", "Label", 220),
                    ("started_at", "Started", 160),
                    ("ended_at", "Ended", 160),
                    ("record_state", "State", 110),
                )
            )
        )
        ops_layout.addWidget(self.ops_table)
        layout.addWidget(ops_box)

        npt_box = QGroupBox("NPT events (as stored)")
        npt_layout = QVBoxLayout(npt_box)
        self.npt_table, self.npt_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("id", "Record ID", 220),
                    ("category", "Category", 140),
                    ("description", "Description", 240),
                    ("started_at", "Started", 160),
                    ("duration_hours", "Hours", 80),
                    ("duration_basis", "Basis", 90),
                    ("status", "Review status", 110),
                    ("lifecycle_status", "Event lifecycle", 130),
                )
            )
        )
        self.npt_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.npt_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        npt_layout.addWidget(self.npt_table)
        npt_actions = QHBoxLayout()
        self.npt_transition_button = QPushButton("Change event lifecycle…")
        self.npt_transition_button.clicked.connect(self._transition_selected_npt)
        self.npt_history_button = QPushButton("Lifecycle history…")
        self.npt_history_button.clicked.connect(self._show_selected_npt_history)
        npt_actions.addWidget(self.npt_transition_button)
        npt_actions.addWidget(self.npt_history_button)
        npt_actions.addStretch(1)
        npt_layout.addLayout(npt_actions)
        layout.addWidget(npt_box)
        self.pages.addWidget(page)

    def _operations_well_changed(self, _index: int) -> None:
        self._refresh_operations()

    def _refresh_operations(self) -> None:
        """Render operations/NPT from controller.operations_overview(); never invents rows."""
        if self.controller.workspace is None:
            return
        try:
            current = self.ops_well_combo.currentData()
            overview = self.controller.operations_overview(str(current or ""))
        except Exception:  # noqa: BLE001 - page must never break the window
            self.ops_rollup_label.setText("NPT roll-up: unavailable")
            return
        with QSignalBlocker(self.ops_well_combo):
            self.ops_well_combo.clear()
            for w in self.controller.list_wells():
                label = str(w.name or "?")
                if w.field_name:
                    label += f"  ({w.field_name})"
                self.ops_well_combo.addItem(label, w.well_id)
            idx = self.ops_well_combo.findData(overview.get("active_well_id"))
            if idx >= 0:
                self.ops_well_combo.setCurrentIndex(idx)
        rollup = overview.get("npt_rollup")
        if rollup:
            self.ops_rollup_label.setText(
                f"NPT roll-up ({rollup['method_id']} v{rollup['method_version']}, "
                f"{rollup['status']}): {rollup['value']} {rollup['unit']} "
                f"over {rollup['records']} records — read from the calculation record."
            )
        else:
            self.ops_rollup_label.setText(
                "NPT roll-up: — (no computed npt.hours_rollup record yet)"
            )
        self.ops_problems_label.setText(f"Problems: {overview.get('problems_count', 0)}")
        self.ops_model.set_rows(overview.get("operations", []))
        self.npt_model.set_rows(overview.get("npt", []))

    def _selected_npt_payload(self) -> dict[str, Any] | None:
        indexes = self.npt_table.selectionModel().selectedRows()
        return dict(self.npt_model.row_payload(indexes[0].row()) or {}) if indexes else None

    def _transition_selected_npt(self) -> None:
        from ..core.enums import NPT_LIFECYCLE_TRANSITIONS, NptLifecycleStatus

        row = self._selected_npt_payload()
        if not row:
            QMessageBox.information(self, "NPT lifecycle", "Select an NPT event first.")
            return
        current = NptLifecycleStatus.parse(row.get("lifecycle_status"))
        if current is None:
            QMessageBox.warning(self, "NPT lifecycle", "The stored lifecycle state is invalid.")
            return
        choices = [state.value for state in NPT_LIFECYCLE_TRANSITIONS[current]]
        if not choices:
            QMessageBox.information(self, "NPT lifecycle", f"{current.value} has no transitions.")
            return
        target, accepted = QInputDialog.getItem(
            self, "Change NPT lifecycle", f"Current state: {current.value}", choices, 0, False
        )
        if not accepted:
            return
        actor, accepted = QInputDialog.getText(
            self, "Actor attribution", "Who is making this change?"
        )
        if not accepted or not actor.strip():
            return
        reason, accepted = QInputDialog.getText(
            self, "Transition reason", "Operational basis for this lifecycle change:"
        )
        if not accepted or not reason.strip():
            return
        try:
            result = self.controller.transition_npt_lifecycle(
                str(row["id"]),
                str(target),
                expected_status=current.value,
                actor=actor,
                reason=reason,
            )
            self.status_label.setText(
                f"NPT {row['id']} lifecycle: {result['from_status']} → {result['to_status']} "
                f"(recorded for {actor.strip()}). Review status {result['status']} is unchanged."
            )
            self._refresh_operations()
            self._refresh_dashboard()
            self._refresh_well_workspace()
        except DrillingIntelligenceError as exc:
            QMessageBox.warning(self, "NPT lifecycle transition refused", str(exc))

    def _show_selected_npt_history(self) -> None:
        row = self._selected_npt_payload()
        if not row:
            QMessageBox.information(self, "NPT lifecycle history", "Select an NPT event first.")
            return
        try:
            history = self.controller.npt_lifecycle_history(str(row["id"]))
            lines = [
                f"{item['created_at']}  {item['from_status']} → {item['to_status']}\n"
                f"  by {item['actor']}: {item['reason']}"
                for item in history
            ]
            QMessageBox.information(
                self,
                "NPT lifecycle history",
                "No explicit lifecycle transitions recorded." if not lines else "\n\n".join(lines),
            )
        except DrillingIntelligenceError as exc:
            QMessageBox.warning(self, "NPT lifecycle history unavailable", str(exc))

    def _build_engineering_modules_page(self) -> None:
        """Phase 5: one tab per engineering module, rows exactly as stored in the registry."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            QLabel(
                "Engineering modules for one well. Every row is read back from the registry as stored; "
                "empty modules render as an empty table, never as invented values."
            )
        )
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Well"))
        self.modules_well_combo = QComboBox()
        self.modules_well_combo.currentIndexChanged.connect(self._modules_well_changed)
        controls.addWidget(self.modules_well_combo, 1)
        self.modules_refresh_button = QPushButton("Refresh")
        self.modules_refresh_button.clicked.connect(self._refresh_engineering_modules)
        controls.addWidget(self.modules_refresh_button)
        layout.addLayout(controls)
        self.modules_tabs = QTabWidget()
        tab_bha_reports = QWidget()
        tab_layout_bha_reports = QVBoxLayout(tab_bha_reports)
        self.modules_table_bha_reports, self.modules_model_bha_reports = self._new_table(
            tuple(
                TableColumn(k, t, w)
                for k, t, w in (
                    ("bha_number", "BHA #", 70),
                    ("report_date", "Date", 110),
                    ("assembly_description", "Assembly", 300),
                    ("record_state", "State", 90),
                    ("status", "Status", 90),
                )
            )
        )
        tab_layout_bha_reports.addWidget(self.modules_table_bha_reports)
        self.modules_tabs.addTab(tab_bha_reports, "BHA")
        tab_bha_components = QWidget()
        tab_layout_bha_components = QVBoxLayout(tab_bha_components)
        self.modules_table_bha_components, self.modules_model_bha_components = self._new_table(
            tuple(
                TableColumn(k, t, w)
                for k, t, w in (
                    ("sequence", "Seq", 50),
                    ("component_type", "Type", 140),
                    ("manufacturer", "Manufacturer", 130),
                    ("model", "Model", 120),
                    ("od_text", "OD", 80),
                    ("length_value", "Length", 90),
                    ("length_unit", "Unit", 60),
                )
            )
        )
        tab_layout_bha_components.addWidget(self.modules_table_bha_components)
        self.modules_tabs.addTab(tab_bha_components, "BHA components")
        tab_bit_records = QWidget()
        tab_layout_bit_records = QVBoxLayout(tab_bit_records)
        self.modules_table_bit_records, self.modules_model_bit_records = self._new_table(
            tuple(
                TableColumn(k, t, w)
                for k, t, w in (
                    ("bit_number", "Bit #", 60),
                    ("run_number", "Run", 50),
                    ("manufacturer", "Manufacturer", 130),
                    ("model", "Model", 120),
                    ("bit_type", "Type", 110),
                    ("iadc_code", "IADC", 70),
                    ("size_text", "Size", 80),
                )
            )
        )
        tab_layout_bit_records.addWidget(self.modules_table_bit_records)
        self.modules_tabs.addTab(tab_bit_records, "Bit")
        tab_mud_reports = QWidget()
        tab_layout_mud_reports = QVBoxLayout(tab_mud_reports)
        self.modules_table_mud_reports, self.modules_model_mud_reports = self._new_table(
            tuple(
                TableColumn(k, t, w)
                for k, t, w in (
                    ("report_number", "Report #", 90),
                    ("report_date", "Date", 110),
                    ("depth_md_value", "Depth MD", 100),
                    ("depth_md_unit", "Unit", 60),
                    ("status", "Status", 90),
                )
            )
        )
        tab_layout_mud_reports.addWidget(self.modules_table_mud_reports)
        self.modules_tabs.addTab(tab_mud_reports, "Mud")
        tab_casing_runs = QWidget()
        tab_layout_casing_runs = QVBoxLayout(tab_casing_runs)
        self.modules_table_casing_runs, self.modules_model_casing_runs = self._new_table(
            tuple(
                TableColumn(k, t, w)
                for k, t, w in (
                    ("string_label", "String", 110),
                    ("string_type", "Type", 90),
                    ("size_text", "Size", 80),
                    ("weight_text", "Weight", 90),
                    ("grade", "Grade", 80),
                    ("connection", "Connection", 110),
                )
            )
        )
        tab_layout_casing_runs.addWidget(self.modules_table_casing_runs)
        self.modules_tabs.addTab(tab_casing_runs, "Casing")
        tab_cement_jobs = QWidget()
        tab_layout_cement_jobs = QVBoxLayout(tab_cement_jobs)
        self.modules_table_cement_jobs, self.modules_model_cement_jobs = self._new_table(
            tuple(
                TableColumn(k, t, w)
                for k, t, w in (
                    ("job_label", "Job", 110),
                    ("stage_text", "Stage", 80),
                    ("job_type", "Type", 120),
                    ("job_date", "Date", 110),
                    ("lead_slurry", "Lead", 120),
                    ("tail_slurry", "Tail", 120),
                )
            )
        )
        tab_layout_cement_jobs.addWidget(self.modules_table_cement_jobs)
        self.modules_tabs.addTab(tab_cement_jobs, "Cement")
        tab_survey_runs = QWidget()
        tab_layout_survey_runs = QVBoxLayout(tab_survey_runs)
        self.modules_table_survey_runs, self.modules_model_survey_runs = self._new_table(
            tuple(
                TableColumn(k, t, w)
                for k, t, w in (
                    ("run_label", "Run", 110),
                    ("survey_tool", "Tool", 140),
                    ("survey_date", "Date", 110),
                    ("station_count", "Stations", 80),
                    ("md_unit", "Unit", 60),
                )
            )
        )
        tab_layout_survey_runs.addWidget(self.modules_table_survey_runs)
        self.modules_tabs.addTab(tab_survey_runs, "Survey")
        tab_survey_stations = QWidget()
        tab_layout_survey_stations = QVBoxLayout(tab_survey_stations)
        self.modules_table_survey_stations, self.modules_model_survey_stations = self._new_table(
            tuple(
                TableColumn(k, t, w)
                for k, t, w in (
                    ("sequence", "Seq", 50),
                    ("md_value", "MD", 90),
                    ("md_unit", "Unit", 60),
                    ("inclination_value", "Incl", 80),
                    ("azimuth_value", "Az", 80),
                    ("tvd_value", "TVD", 90),
                )
            )
        )
        tab_layout_survey_stations.addWidget(self.modules_table_survey_stations)
        self.modules_tabs.addTab(tab_survey_stations, "Survey stations")
        tab_well_control_events = QWidget()
        tab_layout_well_control_events = QVBoxLayout(tab_well_control_events)
        self.modules_table_well_control_events, self.modules_model_well_control_events = (
            self._new_table(
                tuple(
                    TableColumn(k, t, w)
                    for k, t, w in (
                        ("event_label", "Event", 140),
                        ("event_type", "Type", 120),
                        ("occurred_at", "Occurred", 150),
                        ("severity", "Severity", 90),
                        ("sidpp_text", "SIDPP", 90),
                    )
                )
            )
        )
        tab_layout_well_control_events.addWidget(self.modules_table_well_control_events)
        self.modules_tabs.addTab(tab_well_control_events, "Well Control")
        tab_hse_incidents = QWidget()
        tab_layout_hse_incidents = QVBoxLayout(tab_hse_incidents)
        self.modules_table_hse_incidents, self.modules_model_hse_incidents = self._new_table(
            tuple(
                TableColumn(k, t, w)
                for k, t, w in (
                    ("incident_reference", "Ref", 110),
                    ("incident_type", "Type", 120),
                    ("occurred_at", "Occurred", 150),
                    ("severity", "Severity", 90),
                    ("consequence", "Consequence", 160),
                )
            )
        )
        tab_layout_hse_incidents.addWidget(self.modules_table_hse_incidents)
        self.modules_tabs.addTab(tab_hse_incidents, "HSE")
        tab_rigs = QWidget()
        tab_layout_rigs = QVBoxLayout(tab_rigs)
        self.modules_table_rigs, self.modules_model_rigs = self._new_table(
            tuple(
                TableColumn(k, t, w)
                for k, t, w in (
                    ("name", "Rig", 160),
                    ("model", "Model", 140),
                    ("status", "Status", 90),
                    ("horsepower", "HP", 90),
                )
            )
        )
        tab_layout_rigs.addWidget(self.modules_table_rigs)
        self.modules_tabs.addTab(tab_rigs, "Equipment (rigs)")
        layout.addWidget(self.modules_tabs)
        self.pages.addWidget(page)

    def _modules_well_changed(self, _index: int) -> None:
        self._refresh_engineering_modules()

    def _refresh_engineering_modules(self) -> None:
        """Render every module tab from controller.engineering_modules_overview()."""
        if self.controller.workspace is None:
            return
        try:
            current = self.modules_well_combo.currentData()
            overview = self.controller.engineering_modules_overview(str(current or ""))
        except Exception:  # noqa: BLE001 - page must never break the window
            return
        with QSignalBlocker(self.modules_well_combo):
            self.modules_well_combo.clear()
            for w in overview.get("wells", []):
                label = str(w.get("name") or "?")
                if w.get("field_name"):
                    label += f"  ({w['field_name']})"
                self.modules_well_combo.addItem(label, w.get("well_id"))
            idx = self.modules_well_combo.findData(overview.get("active_well_id"))
            if idx >= 0:
                self.modules_well_combo.setCurrentIndex(idx)
        self.modules_model_bha_reports.set_rows(overview.get("bha_reports", []))
        self.modules_model_bha_components.set_rows(overview.get("bha_components", []))
        self.modules_model_bit_records.set_rows(overview.get("bit_records", []))
        self.modules_model_mud_reports.set_rows(overview.get("mud_reports", []))
        self.modules_model_casing_runs.set_rows(overview.get("casing_runs", []))
        self.modules_model_cement_jobs.set_rows(overview.get("cement_jobs", []))
        self.modules_model_survey_runs.set_rows(overview.get("survey_runs", []))
        self.modules_model_survey_stations.set_rows(overview.get("survey_stations", []))
        self.modules_model_well_control_events.set_rows(overview.get("well_control_events", []))
        self.modules_model_hse_incidents.set_rows(overview.get("hse_incidents", []))
        self.modules_model_rigs.set_rows(overview.get("rigs", []))

    def _build_planning_page(self) -> None:
        """Phase 6: plan-vs-actual for one well plus offset wells in the same field."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            QLabel(
                "Planning view for one well: planned vs as-drilled per section (arithmetic on "
                "stored columns; missing sides are labelled, never imputed) and offset wells "
                "from the same field."
            )
        )
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Well"))
        self.planning_well_combo = QComboBox()
        self.planning_well_combo.currentIndexChanged.connect(self._planning_well_changed)
        controls.addWidget(self.planning_well_combo, 1)
        self.planning_refresh_button = QPushButton("Refresh")
        self.planning_refresh_button.clicked.connect(self._refresh_planning)
        controls.addWidget(self.planning_refresh_button)
        layout.addLayout(controls)

        plan_box = QGroupBox("Plan vs actual (per section)")
        plan_layout = QVBoxLayout(plan_box)
        self.planning_plan_table, self.planning_plan_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("section", "Section", 170),
                    ("metric", "Metric", 130),
                    ("status", "Status", 120),
                    ("planned", "Planned", 110),
                    ("actual", "Actual", 110),
                    ("variance", "Variance", 100),
                    ("unit", "Unit", 70),
                )
            )
        )
        plan_layout.addWidget(self.planning_plan_table)
        layout.addWidget(plan_box)

        offset_box = QGroupBox("Offset wells (same field)")
        offset_layout = QVBoxLayout(offset_box)
        self.planning_offset_table, self.planning_offset_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("name", "Well", 220),
                    ("well_id", "Well ID", 260),
                    ("section_count", "Sections", 90),
                )
            )
        )
        offset_layout.addWidget(self.planning_offset_table)
        layout.addWidget(offset_box)
        self.pages.addWidget(page)

    def _planning_well_changed(self, _index: int) -> None:
        self._refresh_planning()

    def _refresh_planning(self) -> None:
        """Render plan-vs-actual and offsets from controller.planning_overview()."""
        if self.controller.workspace is None:
            return
        try:
            current = self.planning_well_combo.currentData()
            overview = self.controller.planning_overview(str(current or ""))
        except Exception:  # noqa: BLE001 - page must never break the window
            return
        with QSignalBlocker(self.planning_well_combo):
            self.planning_well_combo.clear()
            for w in overview.get("wells", []):
                label = str(w.get("name") or "?")
                if w.get("field_name"):
                    label += f"  ({w['field_name']})"
                self.planning_well_combo.addItem(label, w.get("well_id"))
            idx = self.planning_well_combo.findData(overview.get("active_well_id"))
            if idx >= 0:
                self.planning_well_combo.setCurrentIndex(idx)
        self.planning_plan_model.set_rows(overview.get("plan_actual", []))
        self.planning_offset_model.set_rows(overview.get("offsets", []))

    def _build_analytics_page(self) -> None:
        """Phase 8: performance/NPT analytics from verified stored data only.

        Shows the recorded npt.hours_rollup V1 calculation, NPT rows grouped by category
        with their STORED durations (never re-summed here - that is the V1 calculation's
        job), and the stored plan-vs-actual rows. No other derived number is computed.
        """
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            QLabel(
                "Analytics for one well, built only from verified stored records: the computed "
                "npt.hours_rollup V1 calculation record, NPT events as stored, and stored "
                "plan-vs-actual rows. Anything not recorded renders as —."
            )
        )
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Well"))
        self.analytics_well_combo = QComboBox()
        self.analytics_well_combo.currentIndexChanged.connect(self._analytics_well_changed)
        controls.addWidget(self.analytics_well_combo, 1)
        self.analytics_refresh_button = QPushButton("Refresh")
        self.analytics_refresh_button.clicked.connect(self._refresh_analytics)
        controls.addWidget(self.analytics_refresh_button)
        layout.addLayout(controls)

        self.analytics_rollup_label = QLabel("NPT roll-up (V1 record): —")
        self.analytics_rollup_label.setWordWrap(True)
        layout.addWidget(self.analytics_rollup_label)

        npt_box = QGroupBox("NPT events by category (stored durations, not re-summed)")
        npt_layout = QVBoxLayout(npt_box)
        self.analytics_npt_table, self.analytics_npt_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("category", "Category", 180),
                    ("description", "Description", 280),
                    ("started_at", "Started", 150),
                    ("duration_hours", "Hours (stored)", 110),
                    ("duration_basis", "Basis", 90),
                    ("lifecycle_status", "Event lifecycle", 130),
                )
            )
        )
        npt_layout.addWidget(self.analytics_npt_table)
        layout.addWidget(npt_box)

        perf_box = QGroupBox("Plan vs actual (stored rows)")
        perf_layout = QVBoxLayout(perf_box)
        self.analytics_plan_table, self.analytics_plan_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("section", "Section", 170),
                    ("metric", "Metric", 130),
                    ("status", "Status", 120),
                    ("planned", "Planned", 110),
                    ("actual", "Actual", 110),
                    ("variance", "Variance", 100),
                    ("unit", "Unit", 70),
                )
            )
        )
        perf_layout.addWidget(self.analytics_plan_table)
        layout.addWidget(perf_box)
        self.pages.addWidget(page)

    def _analytics_well_changed(self, _index: int) -> None:
        self._refresh_analytics()

    def _refresh_analytics(self) -> None:
        """Render analytics from controller.operations_overview()/planning_overview()."""
        if self.controller.workspace is None:
            return
        try:
            current = self.analytics_well_combo.currentData()
            ops = self.controller.operations_overview(str(current or ""))
            planning = self.controller.planning_overview(str(current or ""))
        except Exception:  # noqa: BLE001 - page must never break the window
            return
        with QSignalBlocker(self.analytics_well_combo):
            self.analytics_well_combo.clear()
            for w in planning.get("wells", []):
                label = str(w.get("name") or "?")
                if w.get("field_name"):
                    label += f"  ({w['field_name']})"
                self.analytics_well_combo.addItem(label, w.get("well_id"))
            idx = self.analytics_well_combo.findData(ops.get("active_well_id"))
            if idx >= 0:
                self.analytics_well_combo.setCurrentIndex(idx)
        rollup = ops.get("npt_rollup")
        if rollup:
            self.analytics_rollup_label.setText(
                f"NPT roll-up (V1 record, {rollup['status']}): {rollup['value']} {rollup['unit']} "
                f"over {rollup['records']} records — from the calculation record, not recomputed."
            )
        else:
            self.analytics_rollup_label.setText("NPT roll-up (V1 record): — (none computed yet)")
        self.analytics_npt_model.set_rows(ops.get("npt", []))
        self.analytics_plan_model.set_rows(planning.get("plan_actual", []))

    def _build_document_center_page(self) -> None:
        """Phase 9a: document center - registered documents and registry counts."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            QLabel(
                "Registered source documents (registry rows as stored, hashes truncated for "
                "display). Filter to one well or list the whole workspace."
            )
        )
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Well"))
        self.docs_well_combo = QComboBox()
        self.docs_well_combo.currentIndexChanged.connect(self._docs_well_changed)
        controls.addWidget(self.docs_well_combo, 1)
        self.docs_refresh_button = QPushButton("Refresh")
        self.docs_refresh_button.clicked.connect(self._refresh_documents)
        controls.addWidget(self.docs_refresh_button)
        layout.addLayout(controls)
        self.docs_counts_label = QLabel("Counts: —")
        self.docs_counts_label.setWordWrap(True)
        layout.addWidget(self.docs_counts_label)
        self.docs_table, self.docs_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("filename", "Filename", 280),
                    ("classification", "Classification", 160),
                    ("processing_status", "Processing", 140),
                    ("well_id", "Well ID", 240),
                    ("sha256", "SHA-256 (16)", 150),
                )
            )
        )
        layout.addWidget(self.docs_table)
        self.pages.addWidget(page)

    def _docs_well_changed(self, _index: int) -> None:
        self._refresh_documents()

    def _refresh_documents(self) -> None:
        if self.controller.workspace is None:
            return
        try:
            current = self.docs_well_combo.currentData()
            overview = self.controller.documents_overview(str(current or ""))
        except Exception:  # noqa: BLE001 - page must never break the window
            return
        with QSignalBlocker(self.docs_well_combo):
            self.docs_well_combo.clear()
            self.docs_well_combo.addItem("(all wells)", "")
            for w in overview.get("wells", []):
                self.docs_well_combo.addItem(str(w.get("name") or "?"), w.get("well_id"))
            idx = self.docs_well_combo.findData(overview.get("active_well_id"))
            if idx >= 0:
                self.docs_well_combo.setCurrentIndex(idx)
        counts = overview.get("counts", {})
        self.docs_counts_label.setText(
            "Counts: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
            if counts
            else "Counts: —"
        )
        self.docs_model.set_rows(overview.get("documents", []))

    def _build_search_page(self) -> None:
        """Phase 9b: cross-module search with citations (SearchService)."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            QLabel(
                "Cross-module search over indexed workspace content. Every hit carries its "
                "citation; nothing is answered without one."
            )
        )
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Well"))
        self.search_well_combo = QComboBox()
        self.search_well_combo.currentIndexChanged.connect(self._search_well_changed)
        controls.addWidget(self.search_well_combo, 1)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search query…")
        self.search_input.returnPressed.connect(self._run_search)
        controls.addWidget(self.search_input, 1)
        self.search_button = QPushButton("Search")
        self.search_button.clicked.connect(self._run_search)
        controls.addWidget(self.search_button)
        layout.addLayout(controls)
        self.search_status_label = QLabel("No search run yet.")
        self.search_status_label.setWordWrap(True)
        layout.addWidget(self.search_status_label)
        self.search_table, self.search_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("kind", "Kind", 130),
                    ("score", "Score", 70),
                    ("snippet", "Snippet", 380),
                    ("citation", "Citation", 220),
                )
            )
        )
        layout.addWidget(self.search_table)
        self.pages.addWidget(page)

    def _search_well_changed(self, _index: int) -> None:
        self._refresh_search_wells()

    def _refresh_search_wells(self) -> None:
        if self.controller.workspace is None:
            return
        try:
            wells = self.controller.list_wells()
        except Exception:  # noqa: BLE001
            return
        with QSignalBlocker(self.search_well_combo):
            self.search_well_combo.clear()
            self.search_well_combo.addItem("(all wells)", "")
            for w in wells:
                self.search_well_combo.addItem(w.name, w.well_id)

    def _run_search(self) -> None:
        if self.controller.workspace is None:
            return
        query = self.search_input.text()
        well_id = str(self.search_well_combo.currentData() or "")
        try:
            result = self.controller.search_workspace(query, well_id)
        except Exception as exc:  # noqa: BLE001 - surfaced, not swallowed
            self.search_status_label.setText(f"Search failed: {exc}")
            return
        if not result.get("query"):
            self.search_status_label.setText("Enter a query.")
            return
        self.search_status_label.setText(
            f"Query {result['query']!r}: {result['total']} hits "
            f"(mode={result['mode']}, fts={result['fts_used']}, truncated={result['truncated']})"
        )
        self.search_model.set_rows(result.get("results", []))

    def _build_copilot_page(self) -> None:
        """Phase 10: grounded AI copilot - answers only from cited workspace records."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            QLabel(
                "Copilot answers are grounded in retrieved workspace records and always carry "
                "citations; they are never authoritative and never invent engineering values. "
                "If no provider is reachable, the page says so instead of guessing."
            )
        )
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Well"))
        self.copilot_well_combo = QComboBox()
        controls.addWidget(self.copilot_well_combo, 1)
        self.copilot_refresh_button = QPushButton("Refresh wells")
        self.copilot_refresh_button.clicked.connect(self._refresh_copilot_wells)
        controls.addWidget(self.copilot_refresh_button)
        layout.addLayout(controls)
        ask_row = QHBoxLayout()
        self.copilot_input = QLineEdit()
        self.copilot_input.setPlaceholderText("Ask about the workspace records…")
        self.copilot_input.returnPressed.connect(self._run_copilot)
        ask_row.addWidget(self.copilot_input, 1)
        self.copilot_ask_button = QPushButton("Ask")
        self.copilot_ask_button.clicked.connect(self._run_copilot)
        ask_row.addWidget(self.copilot_ask_button)
        layout.addLayout(ask_row)
        self.copilot_status_label = QLabel("No question asked yet.")
        self.copilot_status_label.setWordWrap(True)
        layout.addWidget(self.copilot_status_label)
        self.copilot_answer = QTextEdit()
        self.copilot_answer.setReadOnly(True)
        layout.addWidget(self.copilot_answer)
        self.copilot_citations = QListWidget()
        layout.addWidget(QLabel("Citations:"))
        layout.addWidget(self.copilot_citations)
        self.pages.addWidget(page)

    def _refresh_copilot_wells(self) -> None:
        if self.controller.workspace is None:
            return
        try:
            wells = self.controller.list_wells()
        except Exception:  # noqa: BLE001
            return
        with QSignalBlocker(self.copilot_well_combo):
            self.copilot_well_combo.clear()
            self.copilot_well_combo.addItem("(all wells)", "")
            for w in wells:
                self.copilot_well_combo.addItem(w.name, w.well_id)

    def _run_copilot(self) -> None:
        if self.controller.workspace is None:
            return
        question = self.copilot_input.text()
        well_id = str(self.copilot_well_combo.currentData() or "")
        try:
            result = self.controller.ai_copilot(question, well_id)
        except Exception as exc:  # noqa: BLE001 - surfaced, not swallowed
            self.copilot_status_label.setText(f"Copilot failed: {exc}")
            return
        self.copilot_status_label.setText(f"Status: {result.get('status')} — not authoritative.")
        self.copilot_answer.setPlainText(str(result.get("text") or "(no answer)"))
        self.copilot_citations.clear()
        for cite in result.get("citations", []):
            self.copilot_citations.addItem(str(cite))

    def _build_importexport_page(self) -> None:
        """Phase 11: export interop + pointers to the existing import workflows.

        Imports already live on their own pages (Intake, Batch DDR Import, Survey
        Import); this page exports a JSON snapshot of the read-only workspace views.
        """
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            QLabel(
                "Import workflows: Intake (single documents), Batch DDR Import, Survey "
                "Import. Export here writes a JSON snapshot of the workspace's read-only "
                "views - an export, never a verified engineering record. Program/Procedure "
                "export lives on their builder pages."
            )
        )
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Well"))
        self.io_well_combo = QComboBox()
        controls.addWidget(self.io_well_combo, 1)
        self.io_refresh_button = QPushButton("Refresh wells")
        self.io_refresh_button.clicked.connect(self._refresh_io_wells)
        controls.addWidget(self.io_refresh_button)
        layout.addLayout(controls)
        self.io_export_button = QPushButton("Export workspace summary JSON…")
        self.io_export_button.clicked.connect(self._export_summary)
        layout.addWidget(self.io_export_button)
        self.io_status_label = QLabel("No export run yet.")
        self.io_status_label.setWordWrap(True)
        layout.addWidget(self.io_status_label)
        self.pages.addWidget(page)

    def _refresh_io_wells(self) -> None:
        if self.controller.workspace is None:
            return
        try:
            wells = self.controller.list_wells()
        except Exception:  # noqa: BLE001
            return
        with QSignalBlocker(self.io_well_combo):
            self.io_well_combo.clear()
            self.io_well_combo.addItem("(all wells / first well)", "")
            for w in wells:
                self.io_well_combo.addItem(w.name, w.well_id)

    def _export_summary(self) -> None:
        if self.controller.workspace is None:
            return
        path, _selected = QFileDialog.getSaveFileName(
            self, "Export workspace summary", "workspace_summary.json", "JSON (*.json)"
        )
        if not path:
            return
        well_id = str(self.io_well_combo.currentData() or "")
        try:
            result = self.controller.export_workspace_summary(path, well_id)
        except Exception as exc:  # noqa: BLE001 - surfaced, not swallowed
            self.io_status_label.setText(f"Export failed: {exc}")
            return
        self.io_status_label.setText(
            f"Exported {result['path']} (well={result['well_id'] or 'first'}, "
            f"sections={', '.join(result['sections'])}). Export, not a verified record."
        )

    def _build_decision_page(self) -> None:
        """The decision pack, rendered exactly as the service returned it.

        A tree rather than a grid because the pack is a nested plain-value document: converting it
        into columns would mean the widget re-deciding what matters, and this layer's job is to
        display the decision substrate, not to re-interpret it.
        """
        page = QWidget()
        layout = QVBoxLayout(page)
        self.decision_header = QLabel("Load a review to build the decision pack for the well.")
        self.decision_header.setWordWrap(True)
        layout.addWidget(self.decision_header)
        self.decision_tree = QTreeWidget()
        self.decision_tree.setHeaderLabels(["Key", "Value"])
        layout.addWidget(self.decision_tree, 1)
        self.pages.addWidget(page)

    def _build_comparison_page(self) -> None:
        """The comparison pack as a matrix, with a chart view of the same cells.

        The matrix stays authoritative. The chart paints a ReportExhibit built from those
        cells; it does not reorder wells or replace a missing value with zero.
        """
        page = QWidget()
        layout = QVBoxLayout(page)
        controls = QHBoxLayout()
        self.comparison_wells = QListWidget()
        self.comparison_wells.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.comparison_wells.setMaximumHeight(110)
        controls.addWidget(self.comparison_wells, 1)
        side = QVBoxLayout()
        self.comparison_build_button = QPushButton("Build comparison")
        self.comparison_build_button.clicked.connect(self._request_comparison_from_ui)
        side.addWidget(self.comparison_build_button)
        side.addStretch(1)
        controls.addLayout(side)
        layout.addLayout(controls)
        self.comparison_header = QLabel("Tick at least two wells, then build the comparison pack.")
        self.comparison_header.setWordWrap(True)
        layout.addWidget(self.comparison_header)
        self.comparison_authority = QLabel(
            "The matrix is authoritative. Charts are a view of the same cells and do not replace it."
        )
        self.comparison_authority.setWordWrap(True)
        layout.addWidget(self.comparison_authority)
        chart_row = QHBoxLayout()
        self.comparison_chart_selector = QComboBox()
        self.comparison_chart_selector.setObjectName("comparisonChartSelector")
        self.comparison_chart_selector.currentIndexChanged.connect(self._comparison_chart_changed)
        chart_row.addWidget(self.comparison_chart_selector, 1)
        layout.addLayout(chart_row)
        self.comparison_chart = ExhibitChart()
        self.comparison_chart.setObjectName("comparisonExhibitChart")
        layout.addWidget(self.comparison_chart, 1)
        self.comparison_chart_state = QLabel("Chart state: —")
        self.comparison_chart_state.setWordWrap(True)
        self.comparison_chart_state.setObjectName("comparisonChartState")
        layout.addWidget(self.comparison_chart_state)
        self.comparison_table = QTableWidget()
        self.comparison_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.comparison_table.setWordWrap(True)
        layout.addWidget(self.comparison_table, 2)
        self.comparison_observations = QLabel("")
        self.comparison_observations.setWordWrap(True)
        layout.addWidget(self.comparison_observations)
        self.comparison_limitations = QLabel("")
        self.comparison_limitations.setWordWrap(True)
        layout.addWidget(self.comparison_limitations)
        self.pages.addWidget(page)

    def _build_report_page(self) -> None:
        """Report preview and HTML export. The page selects wells; the service composes."""
        page = QWidget()
        layout = QVBoxLayout(page)
        controls = QHBoxLayout()
        self.report_wells = QListWidget()
        self.report_wells.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.report_wells.setMaximumHeight(110)
        controls.addWidget(self.report_wells, 1)
        side = QVBoxLayout()
        self.report_single_button = QPushButton("Report for open well")
        self.report_single_button.clicked.connect(self._request_single_report)
        side.addWidget(self.report_single_button)
        self.report_compare_button = QPushButton("Report for ticked wells")
        self.report_compare_button.clicked.connect(self._request_ticked_report)
        side.addWidget(self.report_compare_button)
        self.report_offsets_button = QPushButton("Discovered offsets of open well")
        self.report_offsets_button.clicked.connect(self._request_offset_report)
        side.addWidget(self.report_offsets_button)
        self.report_export_button = QPushButton("Export HTML…")
        self.report_export_button.clicked.connect(self._export_report_dialog)
        side.addWidget(self.report_export_button)
        self.report_verify_button = QPushButton("Verify citations")
        self.report_verify_button.clicked.connect(self._request_report_audit)
        side.addWidget(self.report_verify_button)
        controls.addLayout(side)
        layout.addLayout(controls)
        self.report_header = QLabel(
            "Build a report from the open well, ticked wells, or discovered offsets."
        )
        self.report_header.setWordWrap(True)
        self.report_header.setObjectName("reportHeader")
        layout.addWidget(self.report_header)
        self.report_chart_selector = QComboBox()
        self.report_chart_selector.setObjectName("reportChartSelector")
        self.report_chart_selector.currentIndexChanged.connect(self._report_chart_changed)
        layout.addWidget(self.report_chart_selector)
        self.report_chart = ExhibitChart()
        self.report_chart.setObjectName("reportExhibitChart")
        layout.addWidget(self.report_chart, 1)
        self.report_chart_state = QLabel("Chart state: —")
        self.report_chart_state.setWordWrap(True)
        layout.addWidget(self.report_chart_state)
        self.report_sections = QLabel("")
        self.report_sections.setWordWrap(True)
        layout.addWidget(self.report_sections)
        self.report_limitations = QLabel("")
        self.report_limitations.setWordWrap(True)
        layout.addWidget(self.report_limitations)
        self.report_lineage = QLabel(
            "Evidence lineage appears after a report is built. "
            "Citation verification was not requested."
        )
        self.report_lineage.setWordWrap(True)
        self.report_lineage.setObjectName("reportLineage")
        layout.addWidget(self.report_lineage)
        self.pages.addWidget(page)

    def _build_sections_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            QLabel(
                "Sections are read-only here. Select a row to inspect its complete stored values "
                "and provenance; planned targets remain separate from as-drilled actuals."
            )
        )
        self.sections_table, self.sections_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("sequence", "Seq", 60),
                    ("name", "Section", 180),
                    ("hole_size_in", "Hole size", 100),
                    ("casing_program", "Casing program", 210),
                    ("top_depth_value", "Top depth", 100),
                    ("bottom_depth_value", "Bottom depth", 110),
                    ("bottom_depth_unit", "Depth unit", 90),
                    ("actual_duration_days", "Actual days", 100),
                    ("actual_mud_weight_value", "Actual mud", 100),
                    ("actual_mud_weight_unit", "Mud unit", 90),
                )
            )
        )
        section_selection = self.sections_table.selectionModel()
        section_selection.currentChanged.connect(self._section_selection_changed)
        section_selection.selectionChanged.connect(self._section_rows_selection_changed)
        self.sections_detail = self._new_detail_tree()
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.sections_table)
        splitter.addWidget(self.sections_detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter)
        self.pages.addWidget(page)

    def _build_plan_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.plan_table, self.plan_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("section", "Section", 180),
                    ("section_id", "Section ID", 220),
                    ("metric", "Metric", 130),
                    ("status", "Status", 110),
                    ("planned", "Planned", 100),
                    ("actual", "Actual", 100),
                    ("variance", "Variance", 100),
                    ("unit", "Unit", 75),
                    ("program_id", "Program ID", 220),
                    ("target_id", "Target ID", 220),
                )
            )
        )
        layout.addWidget(self.plan_table)
        self.pages.addWidget(page)

    def _build_records_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        filters = QHBoxLayout()
        filters.addWidget(QLabel("Type"))
        self.record_type_filter = QComboBox()
        self.record_type_filter.currentTextChanged.connect(self._record_filters_changed)
        filters.addWidget(self.record_type_filter)
        filters.addWidget(QLabel("Status"))
        self.record_status_filter = QComboBox()
        self.record_status_filter.currentTextChanged.connect(self._record_filters_changed)
        filters.addWidget(self.record_status_filter)
        filters.addWidget(QLabel("State"))
        self.record_state_filter = QComboBox()
        self.record_state_filter.addItems(["All", "CURRENT", "HISTORICAL"])
        self.record_state_filter.currentTextChanged.connect(self._record_filters_changed)
        filters.addWidget(self.record_state_filter)
        self.record_text_filter = QLineEdit()
        self.record_text_filter.setPlaceholderText("Filter type, id, scope, or record data…")
        self.record_text_filter.textChanged.connect(self._record_filters_changed)
        filters.addWidget(self.record_text_filter, 1)
        layout.addLayout(filters)

        action_box = QGroupBox("Confirmed domain action")
        action_layout = QVBoxLayout(action_box)
        action_controls = QHBoxLayout()
        action_controls.addWidget(QLabel("Action"))
        self.record_action_combo = QComboBox()
        self.record_action_combo.setMinimumWidth(190)
        self.record_action_combo.currentIndexChanged.connect(self._record_action_changed)
        action_controls.addWidget(self.record_action_combo)
        action_controls.addWidget(QLabel("Actor"))
        self.record_actor_input = QLineEdit()
        self.record_actor_input.setPlaceholderText("required: user or reviewer id")
        self.record_actor_input.setClearButtonEnabled(True)
        action_controls.addWidget(self.record_actor_input, 1)
        action_controls.addWidget(QLabel("Reason / note"))
        self.record_reason_input = QLineEdit()
        self.record_reason_input.setPlaceholderText("required where the domain rule says so")
        self.record_reason_input.setClearButtonEnabled(True)
        action_controls.addWidget(self.record_reason_input, 2)
        self.record_action_button = QPushButton("Confirm action…")
        self.record_action_button.clicked.connect(self.confirm_record_action)
        action_controls.addWidget(self.record_action_button)
        action_layout.addLayout(action_controls)
        self.record_action_hint = QLabel(
            "Select a current record to see actions derived from its domain lifecycle."
        )
        self.record_action_hint.setWordWrap(True)
        action_layout.addWidget(self.record_action_hint)
        layout.addWidget(action_box)

        splitter = QSplitter(Qt.Orientation.Vertical)
        self.records_table = QTableView()
        self.records_model = ReviewRecordsModel(parent=self.records_table)
        self.records_proxy = ReviewRecordFilterProxy(parent=self.records_table)
        self.records_proxy.setSourceModel(self.records_model)
        _configure_table(self.records_table, self.records_proxy)
        self.records_table.selectionModel().currentChanged.connect(self._record_selection_changed)
        splitter.addWidget(self.records_table)
        self.record_detail = self._new_detail_tree()
        splitter.addWidget(self.record_detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter)
        self.pages.addWidget(page)

    def _build_evidence_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.evidence_summary = QLabel(
            "Citation audit not run. Select Verify citations to re-read source files."
        )
        self.evidence_summary.setWordWrap(True)
        layout.addWidget(self.evidence_summary)
        source_controls = QHBoxLayout()
        self.open_source_button = QPushButton("Open selected source")
        self.open_source_button.setToolTip(
            "Open the existing cited source file; review does not calculate or rewrite it."
        )
        self.open_source_button.clicked.connect(self.open_selected_source)
        source_controls.addWidget(self.open_source_button)
        self.source_navigation_label = QLabel(
            "Select evidence to see its recorded source path and locator."
        )
        self.source_navigation_label.setWordWrap(True)
        source_controls.addWidget(self.source_navigation_label, 1)
        layout.addLayout(source_controls)
        self.evidence_table, self.evidence_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("record_type", "Type", 140),
                    ("record_id", "Record ID", 220),
                    ("provenance_count", "Provenance", 100),
                    ("evidence_count", "Evidence", 90),
                    ("source_path", "Source path", 260),
                    ("citation_audit", "Citation", 130),
                )
            )
        )
        layout.addWidget(self.evidence_table, 1)
        self.evidence_table.selectionModel().currentChanged.connect(
            self._evidence_selection_changed
        )
        self.audit_table, self.audit_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("identity", "Identity", 300),
                    ("source_type", "Source", 110),
                    ("citation", "Citation", 260),
                    ("status", "Status", 130),
                    ("check", "Check", 100),
                    ("detail", "Detail", 420),
                    ("expected_sha256", "Expected hash", 260),
                    ("actual_sha256", "Actual hash", 260),
                )
            )
        )
        layout.addWidget(self.audit_table, 1)
        self.pages.addWidget(page)

    def _build_conflicts_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        conflict_action_box = QGroupBox("Resolve selected conflict")
        conflict_action_layout = QVBoxLayout(conflict_action_box)
        conflict_controls = QHBoxLayout()
        conflict_controls.addWidget(QLabel("Candidate"))
        self.conflict_candidate_combo = QComboBox()
        self.conflict_candidate_combo.setMinimumWidth(260)
        conflict_controls.addWidget(self.conflict_candidate_combo)
        conflict_controls.addWidget(QLabel("Actor"))
        self.conflict_actor_input = QLineEdit()
        self.conflict_actor_input.setPlaceholderText("required: user or reviewer id")
        self.conflict_actor_input.setClearButtonEnabled(True)
        conflict_controls.addWidget(self.conflict_actor_input, 1)
        conflict_controls.addWidget(QLabel("Reason / note"))
        self.conflict_reason_input = QLineEdit()
        self.conflict_reason_input.setPlaceholderText("why this candidate governs")
        self.conflict_reason_input.setClearButtonEnabled(True)
        conflict_controls.addWidget(self.conflict_reason_input, 2)
        self.conflict_action_button = QPushButton("Confirm resolution…")
        self.conflict_action_button.clicked.connect(self.confirm_conflict_action)
        conflict_controls.addWidget(self.conflict_action_button)
        conflict_action_layout.addLayout(conflict_controls)
        self.conflict_action_hint = QLabel(
            "Select an open conflict to choose one of its recorded candidates."
        )
        self.conflict_action_hint.setWordWrap(True)
        conflict_action_layout.addWidget(self.conflict_action_hint)
        layout.addWidget(conflict_action_box)
        splitter = QSplitter(Qt.Orientation.Vertical)
        self.conflicts_table, self.conflicts_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("conflict_id", "Conflict ID", 220),
                    ("lookup_key", "Lookup key", 300),
                    ("property_name", "Property", 160),
                    ("status", "Status", 120),
                    ("current", "Current", 90),
                    ("candidate_count", "Candidates", 100),
                )
            )
        )
        splitter.addWidget(self.conflicts_table)
        self.conflict_detail = self._new_detail_tree()
        splitter.addWidget(self.conflict_detail)
        self.conflicts_table.selectionModel().currentChanged.connect(
            self._conflict_selection_changed
        )
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter)
        self.pages.addWidget(page)

    def _build_relations_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.relations_table, self.relations_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("relation", "Relation", 180),
                    ("source_type", "Source type", 120),
                    ("source_id", "Source ID", 230),
                    ("target_type", "Target type", 120),
                    ("target_id", "Target ID", 230),
                    ("note", "Note", 260),
                    ("provenance", "Provenance", 260),
                )
            )
        )
        layout.addWidget(self.relations_table)
        self.pages.addWidget(page)

    def _build_calculations_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)

        execute_box = QGroupBox("Explicit NPT roll-up V1 execution")
        execute_layout = QVBoxLayout(execute_box)
        execute_controls = QHBoxLayout()
        execute_controls.addWidget(QLabel("Actor"))
        self.calculation_actor_input = QLineEdit()
        self.calculation_actor_input.setPlaceholderText("required: user or reviewer id")
        self.calculation_actor_input.setClearButtonEnabled(True)
        execute_controls.addWidget(self.calculation_actor_input, 1)
        execute_controls.addWidget(QLabel("Supersedes"))
        self.calculation_supersedes_input = QLineEdit()
        self.calculation_supersedes_input.setPlaceholderText("optional calculation id")
        self.calculation_supersedes_input.setClearButtonEnabled(True)
        execute_controls.addWidget(self.calculation_supersedes_input, 1)
        self.calculation_confirm = QCheckBox("I explicitly confirmed execution")
        self.calculation_confirm.setToolTip(
            "Review, ingestion, indexing and stale detection never execute calculations."
        )
        execute_controls.addWidget(self.calculation_confirm)
        self.calculation_execute_button = QPushButton("Run NPT roll-up")
        self.calculation_execute_button.clicked.connect(self.run_calculation)
        execute_controls.addWidget(self.calculation_execute_button)
        execute_layout.addLayout(execute_controls)
        self.calculation_result_label = QLabel(
            "No calculation has been executed from this workbench."
        )
        self.calculation_result_label.setWordWrap(True)
        execute_layout.addWidget(self.calculation_result_label)
        layout.addWidget(execute_box)

        gate_box = QGroupBox("Execution gate policy")
        gate_layout = QVBoxLayout(gate_box)
        self.calculation_gate_banner = QLabel(
            "Only npt.hours_rollup V1 is executable from this app. Every other calculation "
            "method is OWNER-GATED: the service gate refuses it before any input is read. "
            "Recorded calculations are listed read-only below."
        )
        self.calculation_gate_banner.setWordWrap(True)
        gate_layout.addWidget(self.calculation_gate_banner)
        self.calculation_gate_table, self.calculation_gate_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("method_id", "Method", 200),
                    ("versions", "Versions", 120),
                    ("records", "Records", 90),
                    ("gate", "Execution gate", 160),
                )
            )
        )
        gate_layout.addWidget(self.calculation_gate_table)
        layout.addWidget(gate_box)

        self.calculations_table, self.calculations_model = self._new_table(
            tuple(
                TableColumn(key, title, width)
                for key, title, width in (
                    ("record_id", "Calculation ID", 230),
                    ("method_id", "Method", 170),
                    ("method_version", "Version", 100),
                    ("calculation_type", "Type", 130),
                    ("status", "Status", 120),
                    ("current", "Current", 90),
                    ("indexed_inputs", "Indexed inputs", 110),
                    ("outputs", "Outputs", 260),
                    ("execution", "Execution", 140),
                    ("dependency", "Dependency", 180),
                    ("reproducibility", "Reproducibility", 250),
                )
            )
        )
        layout.addWidget(self.calculations_table)
        self.pages.addWidget(page)

    def _refresh_calculation_gates(self) -> None:
        """Render the method execution-gate table from controller.calculations_overview()."""
        if self.controller.workspace is None:
            return
        try:
            overview = self.controller.calculations_overview("")
        except Exception:  # noqa: BLE001 - panel degrades silently, never crashes the page
            return
        rows = []
        for m in overview.get("methods", []):
            rows.append(
                {
                    "method_id": m.get("method_id"),
                    "versions": ", ".join(m.get("versions", [])),
                    "records": m.get("records"),
                    "gate": m.get("gate"),
                }
            )
        self.calculation_gate_model.set_rows(rows)

    def _build_history_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.history_message = QLabel(
            "History mode shows preserved historical rows returned by DomainReviewService."
        )
        self.history_message.setWordWrap(True)
        layout.addWidget(self.history_message)
        self.history_table = QTableView()
        self.history_model = ReviewRecordsModel(parent=self.history_table)
        _configure_table(self.history_table, self.history_model)
        layout.addWidget(self.history_table)
        self.pages.addWidget(page)

    @staticmethod
    def _new_detail_tree() -> QTreeWidget:
        tree = QTreeWidget()
        tree.setColumnCount(2)
        tree.setHeaderLabels(["Field", "Value"])
        tree.setAlternatingRowColors(True)
        tree.setUniformRowHeights(False)
        tree.header().setStretchLastSection(True)
        return tree

    # -- workspace and review actions -------------------------------------
    @Slot()
    def choose_workspace(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Open existing workspace")
        if directory:
            self.open_workspace_path(directory)

    def open_workspace_path(self, path: str, well_reference: str = "") -> bool:
        try:
            info = self.controller.open_workspace(path, config_path=self._config_path or None)
            choices = tuple(self.controller.list_wells())
        except Exception as exc:  # noqa: BLE001  # preserve a visible UI boundary for all open failures
            self._show_exception("workspace", exc)
            return False

        self._well_choices = choices
        self._start_intake_operation("list")
        self.workspace_label.setText(f"{info['name']}  ·  {info['root']}")
        self.workspace_label.setToolTip(
            f"Database: {info['database_path']}\nSchema: {_value_text(info.get('schema'))}"
        )
        self.well_combo.blockSignals(True)
        self.well_combo.clear()
        for choice in choices:
            self.well_combo.addItem(choice.label, choice.well_id)
            self.well_combo.setItemData(
                self.well_combo.count() - 1,
                f"{choice.name} | {choice.lifecycle_status or 'status unavailable'} | {choice.well_id}",
                Qt.ItemDataRole.ToolTipRole,
            )
        self.comparison_wells.blockSignals(True)
        self.comparison_wells.clear()
        for choice in choices:
            item = QListWidgetItem(choice.name or choice.label)
            item.setData(Qt.ItemDataRole.UserRole, choice.well_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            item.setToolTip(choice.well_id)
            self.comparison_wells.addItem(item)
        self.comparison_wells.blockSignals(False)
        self.report_wells.blockSignals(True)
        self.report_wells.clear()
        for choice in choices:
            item = QListWidgetItem(choice.name or choice.label)
            item.setData(Qt.ItemDataRole.UserRole, choice.well_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            item.setToolTip(choice.well_id)
            self.report_wells.addItem(item)
        self.report_wells.blockSignals(False)
        selected = self._select_well(well_reference)
        self.well_combo.blockSignals(False)
        if not choices:
            self._review = None
            self._ddr_records_by_id = {}
            self.ddr_table.setRowCount(0)
            self._ddr_set_record(None)
            self._set_status("Workspace opened, but no registered wells are available.")
            self._set_busy(False)
            return True
        if selected >= 0:
            self.well_combo.setCurrentIndex(selected)
            self.request_review(verify_citations=False)
            self._refresh_ddr_reports()
        return True

    def _select_well(self, reference: str = "") -> int:
        if not self._well_choices:
            return -1
        wanted = reference.strip()
        if wanted:
            for index, choice in enumerate(self._well_choices):
                if wanted in {choice.well_id, choice.name}:
                    return index
            self._set_status(f"No well matches {wanted!r}; showing the first registered well.")
        return 0

    @Slot(int)
    def _well_changed(self, _index: int) -> None:
        if self.well_combo.currentData() and self.controller.workspace is not None:
            self.request_review(verify_citations=False)
            self._refresh_ddr_reports()

    @Slot(int)
    def _lifecycle_changed(self, _index: int) -> None:
        if self.well_combo.currentData() and self.controller.workspace is not None:
            self.request_review(verify_citations=False)

    def request_review(self, *, verify_citations: bool) -> None:
        if self._closing:
            return
        if self._review_thread is not None:
            return
        well_id = str(self.well_combo.currentData() or "")
        if not well_id:
            self._set_status("Select a well before loading a review.")
            return
        lifecycle = str(self.lifecycle_combo.currentData() or "current")
        action = "Verifying citations" if verify_citations else "Loading review"
        self._set_status(f"{action} for {self.well_combo.currentText()} ({lifecycle})…")
        self.banner.setVisible(False)
        self._set_busy(True)

        thread = QThread(self)
        worker = ReviewWorker(
            self.controller,
            well_id,
            lifecycle,
            verify_citations,
            parent=None,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._review_succeeded)
        worker.failed.connect(self._review_failed)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        self._review_thread = thread
        self._review_worker = worker
        self._track_worker_lifecycle(
            "_review_thread", "_review_worker", thread, worker, self._review_thread_finished
        )
        thread.start()

    @Slot(object)
    def _review_succeeded(self, review: DomainReview) -> None:
        if self._closing:
            return
        if self._review is not None and self._review.to_dict() == review.to_dict():
            # The identical review is already rendered (e.g. set directly before a
            # background reload completed). Re-rendering would reset the user's
            # current selection, so only the status line is refreshed.
            self._set_status(
                f"Review already loaded: {review.record_count} records for "
                f"{review.request.get('lifecycle', 'current')}."
            )
            return
        self.set_review(review)
        audit = "; citations audited" if review.citation_audit is not None else ""
        self._set_status(
            f"Loaded {review.record_count} records for {review.request.get('lifecycle', 'current')} review{audit}."
        )
        self._request_decision(str(review.request.get("well_id") or ""))
        self._preselect_comparison_well(str(review.request.get("well_id") or ""))

    def _request_decision(self, well_id: str) -> None:
        if self._closing:
            return
        """Fetch the pack for the same well, off the GUI thread, after every review load.

        A failure here is a status line and nothing else: the review already on screen stays, and
        a decision-pack problem can never corrupt the service or the record views - both are
        read-only surfaces.
        """
        if self._decision_thread is not None or not well_id:
            return
        thread = QThread(self)
        worker = DecisionWorker(self.controller, well_id, parent=None)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._decision_succeeded)
        worker.failed.connect(self._decision_failed)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        self._decision_thread = thread
        self._decision_worker = worker
        self._track_worker_lifecycle(
            "_decision_thread", "_decision_worker", thread, worker, self._decision_thread_finished
        )
        thread.start()

    @Slot(object)
    def _decision_succeeded(self, payload: dict) -> None:
        if self._closing:
            return
        self.set_decision(payload)

    @Slot(object)
    def _decision_failed(self, error: WorkerError) -> None:
        if self._closing:
            return
        self._set_status(f"Decision pack {error.category}: {error.message}", error=True)

    @Slot()
    def _decision_thread_finished(self) -> None:
        self._complete_worker_lifecycle("_decision_thread", "_decision_worker")

    def set_decision(self, payload: dict) -> None:
        """Render a complete DecisionPack payload: label, tree, nothing reinterpreted."""
        subject = payload.get("subject") or {}
        schema = str(payload.get("schema") or "")
        label = f"{subject.get('name') or subject.get('id') or '—'} · {subject.get('kind') or ''}"
        header = f"Decision pack {schema} · scope: {label}"
        limitations = payload.get("limitations") or []
        if limitations:
            header += f" · {len(limitations)} limitation(s)"
        self.decision_header.setText(header)
        _fill_tree(self.decision_tree, payload)
        self.decision_tree.expandToDepth(1)
        self._set_status(
            f"Decision pack loaded for {subject.get('name') or 'well'} "
            f"({len(payload.get('observations') or [])} observation(s))."
        )

    def _preselect_comparison_well(self, well_id: str) -> None:
        """Tick the review's well in the comparison list so a second tick starts a pair."""
        if not well_id:
            return
        for index in range(self.comparison_wells.count()):
            item = self.comparison_wells.item(index)
            if str(item.data(Qt.ItemDataRole.UserRole) or "") == well_id:
                item.setCheckState(Qt.CheckState.Checked)
                return

    @Slot()
    def _request_comparison_from_ui(self) -> None:
        well_ids: list[str] = []
        for index in range(self.comparison_wells.count()):
            item = self.comparison_wells.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                value = str(item.data(Qt.ItemDataRole.UserRole) or "")
                if value:
                    well_ids.append(value)
        self._request_comparison(well_ids)

    def _request_comparison(self, well_ids: Sequence[str]) -> None:
        if self._closing:
            return
        """Fetch the comparison pack off the GUI thread; failures change only the status.

        Every rule (two wells minimum, known ids, unit comparability) lives behind the
        service boundary - the window selects and displays, nothing else.
        """
        if self._comparison_thread is not None:
            return
        if len(well_ids) < 2:
            self._set_status("Comparison needs at least two wells ticked.", error=True)
            return
        thread = QThread(self)
        worker = ComparisonWorker(self.controller, well_ids, parent=None)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._comparison_succeeded)
        worker.failed.connect(self._comparison_failed)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        self._comparison_thread = thread
        self._comparison_worker = worker
        self._track_worker_lifecycle(
            "_comparison_thread",
            "_comparison_worker",
            thread,
            worker,
            self._comparison_thread_finished,
        )
        thread.start()

    @Slot(object)
    def _comparison_succeeded(self, payload: dict) -> None:
        if self._closing:
            return
        self.set_comparison(payload)

    @Slot(object)
    def _comparison_failed(self, error: WorkerError) -> None:
        if self._closing:
            return
        self._set_status(f"Comparison pack {error.category}: {error.message}", error=True)

    @Slot()
    def _comparison_thread_finished(self) -> None:
        self._complete_worker_lifecycle("_comparison_thread", "_comparison_worker")

    def set_comparison(self, payload: dict) -> None:
        """Render a complete ComparisonPack payload as the matrix it is.

        One row per metric, one column per subject, the verdict last.  An absent value is
        the em dash every other page uses - visibly different from a recorded zero - and
        each cell carries its value state and comparability as a tooltip.  Nothing is
        recomputed: the table shows the pack's own cells.
        """
        basis = payload.get("basis") or {}
        subjects = basis.get("subjects") or []
        names = [str(s.get("name") or s.get("well_id") or "") for s in subjects]
        header = f"Comparison pack {payload.get('schema')} · basis: {basis.get('kind')} · {', '.join(names) or 'no subjects'}"
        window = basis.get("window") or {}
        if window.get("applied"):
            header += f" · window {window.get('since') or '...'} to {window.get('until') or '...'}"
        limitations = payload.get("limitations") or []
        if limitations:
            header += f" · {len(limitations)} limitation(s)"
        self.comparison_header.setText(header)

        rows: list[Mapping[str, Any]] = []
        for section in payload.get("sections") or []:
            for row in section.get("metrics") or []:
                rows.append(row)
        columns = ["Metric", *names, "State"]
        self.comparison_table.clear()
        self.comparison_table.setColumnCount(len(columns))
        self.comparison_table.setRowCount(len(rows))
        self.comparison_table.setHorizontalHeaderLabels(columns)
        for row_index, row in enumerate(rows):
            metric_item = QTableWidgetItem(str(row.get("metric") or ""))
            metric_item.setToolTip(str(row.get("label") or ""))
            self.comparison_table.setItem(row_index, 0, metric_item)
            values = row.get("values") or {}
            for column_index, subject in enumerate(subjects, start=1):
                cell = values.get(str(subject.get("well_id"))) or {}
                value = cell.get("value")
                text = _value_text(value)
                if value is not None and cell.get("unit"):
                    text = f"{text} {cell['unit']}"
                cell_item = QTableWidgetItem(text)
                cell_item.setToolTip(
                    f"value_state: {cell.get('value_state', '—')}\n"
                    f"comparability: {cell.get('comparability', '—')}"
                )
                self.comparison_table.setItem(row_index, column_index, cell_item)
            state_item = QTableWidgetItem(str(row.get("comparability") or ""))
            self.comparison_table.setItem(row_index, len(subjects) + 1, state_item)
        self.comparison_table.resizeColumnsToContents()
        self.comparison_table.horizontalHeader().setStretchLastSection(True)

        observations = payload.get("observations") or []
        self.comparison_observations.setText("\n".join(f"• {line}" for line in observations))
        self.comparison_limitations.setText(
            "Limitations: " + ", ".join(limitations) if limitations else "Limitations: none"
        )
        self._set_status(
            f"Comparison pack loaded for {len(subjects)} well(s) ({len(rows)} metric row(s))."
        )
        self._load_comparison_exhibits(payload)

    def _load_comparison_exhibits(self, payload: dict) -> None:
        """Chart specs from the pack already on screen. No database, no second fold."""
        exhibits = [item.payload() for item in exhibits_from_comparison(payload)]
        self._comparison_exhibits = {item["exhibit_id"]: item for item in exhibits}
        self.comparison_chart_selector.blockSignals(True)
        self.comparison_chart_selector.clear()
        for item in exhibits:
            self.comparison_chart_selector.addItem(
                f"{item.get('title')} [{item.get('state')}]",
                item.get("exhibit_id"),
            )
        preferred = next(
            (index for index, item in enumerate(exhibits) if item.get("state") == "RENDERED"), 0
        )
        if exhibits:
            self.comparison_chart_selector.setCurrentIndex(preferred)
            self._show_comparison_exhibit(str(exhibits[preferred].get("exhibit_id") or ""))
        self.comparison_chart_selector.blockSignals(False)

    @Slot(int)
    def _comparison_chart_changed(self, index: int) -> None:
        if index < 0:
            return
        exhibit_id = str(self.comparison_chart_selector.itemData(index) or "")
        self._show_comparison_exhibit(exhibit_id)

    def _show_comparison_exhibit(self, exhibit_id: str) -> None:
        exhibit = self._comparison_exhibits.get(exhibit_id)
        if exhibit is None:
            self.comparison_chart.set_exhibit(None)
            self.comparison_chart_state.setText("Chart state: —")
            return
        self.comparison_chart.set_exhibit(exhibit)
        reason = exhibit.get("reason") or exhibit.get("caption") or ""
        self.comparison_chart_state.setText(f"Chart state: {exhibit.get('state')}. {reason}")

    def _checked_report_wells(self) -> list[str]:
        well_ids: list[str] = []
        for index in range(self.report_wells.count()):
            item = self.report_wells.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                value = str(item.data(Qt.ItemDataRole.UserRole) or "")
                if value:
                    well_ids.append(value)
        return well_ids

    def _open_well_id(self) -> str:
        return str(self.well_combo.currentData() or "")

    @Slot()
    def _request_single_report(self) -> None:
        well_id = self._open_well_id()
        if not well_id:
            self._set_status("Open a well before building its report.", error=True)
            return
        self._request_report(well_ids=[well_id])

    @Slot()
    def _request_ticked_report(self) -> None:
        well_ids = self._checked_report_wells()
        if not well_ids:
            self._set_status("Tick at least one well, or use the open-well report.", error=True)
            return
        self._request_report(well_ids=well_ids)

    @Slot()
    def _request_offset_report(self) -> None:
        well_id = self._open_well_id()
        if not well_id:
            self._set_status("Open a well before discovering offsets.", error=True)
            return
        self._request_report(anchor=well_id)

    def _request_report(
        self,
        *,
        well_ids: Sequence[str] = (),
        anchor: str = "",
        offsets: Sequence[str] = (),
    ) -> None:
        if self._closing:
            return
        if self._report_thread is not None:
            return
        thread = QThread(self)
        worker = ReportWorker(
            self.controller,
            well_ids=well_ids,
            anchor=anchor,
            offsets=offsets,
            parent=None,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._report_succeeded)
        worker.failed.connect(self._report_failed)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        self._report_thread = thread
        self._report_worker = worker
        self._track_worker_lifecycle(
            "_report_thread", "_report_worker", thread, worker, self._report_thread_finished
        )
        thread.start()

    @Slot(object)
    def _report_succeeded(self, payload: dict) -> None:
        if self._closing:
            return
        self.set_report(payload)

    @Slot(object)
    def _report_failed(self, error: WorkerError) -> None:
        if self._closing:
            return
        self._set_status(f"Report {error.category}: {error.message}", error=True)

    @Slot()
    def _report_thread_finished(self) -> None:
        self._complete_worker_lifecycle("_report_thread", "_report_worker")

    def _show_report_lineage(self, payload: dict, audit: dict | None) -> None:
        from ..reporting.lineage import traceability_manifest

        manifest = traceability_manifest(payload).to_dict()
        counts: dict[str, int] = {}
        for source in manifest.get("sources") or []:
            state = str(source.get("relationship") or "")
            counts[state] = counts.get(state, 0) + 1
        summary = ", ".join(f"{key} {counts[key]}" for key in sorted(counts)) or "none"
        if audit is None:
            notice = "Citation verification was not requested."
            detail = ""
        else:
            notice = (
                f"Citation verification requested. Overall {audit.get('overall')}. "
                f"eligible {audit.get('eligible')}, attempted {audit.get('attempted')}, "
                f"completed {audit.get('completed')}, omitted {audit.get('omitted')}."
            )
            seen: list[str] = []
            for entry in audit.get("entries") or []:
                if not isinstance(entry, dict):
                    continue
                line = " / ".join(
                    str(entry.get(key) or "")
                    for key in ("resolution", "scope_status", "lifecycle", "citation_status")
                    if entry.get(key)
                )
                if line and line not in seen:
                    seen.append(line)
            detail = " States: " + "; ".join(seen[:8]) if seen else ""
        self.report_lineage.setText(
            f"Evidence lineage: {summary}. Unlinked {len(manifest.get('unlinked') or [])}. "
            f"{notice}{detail} A citation match is not scope, freshness, or complete coverage."
        )

    @Slot()
    def _request_report_audit(self) -> None:
        if self._closing:
            return
        if not self._report_payload:
            self._set_status("Build a report before verifying citations.", error=True)
            return
        if self._report_audit_thread is not None:
            self._set_status("Citation verification is already running.")
            return
        generation = self._report_audit_generation
        self._report_audit_identity = str(self._report_payload.get("identity") or "")
        self.report_verify_button.setEnabled(False)
        thread = QThread(self)
        worker = ReportAuditWorker(self.controller, dict(self._report_payload), parent=None)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(
            lambda payload, generation=generation: self._report_audit_succeeded(payload, generation)
        )
        worker.failed.connect(
            lambda error, generation=generation: self._report_audit_failed(error, generation)
        )
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        self._report_audit_thread = thread
        self._report_audit_worker = worker
        self._track_worker_lifecycle(
            "_report_audit_thread",
            "_report_audit_worker",
            thread,
            worker,
            self._report_audit_thread_finished,
        )
        thread.start()
        self._set_status("Verifying citations…")

    @Slot(object)
    def _report_audit_succeeded(self, payload: dict, generation: int) -> None:
        if self._closing:
            return
        if generation != self._report_audit_generation or not self._report_payload:
            return
        if str(payload.get("report_identity") or "") != str(
            self._report_payload.get("identity") or ""
        ):
            self._set_status("Ignored a citation audit for a report that is no longer displayed.")
            return
        self._report_audit = payload
        self._show_report_lineage(self._report_payload, payload)
        self._set_status(f"Citation audit {payload.get('overall')}.")

    @Slot(object)
    def _report_audit_failed(self, error: WorkerError, generation: int) -> None:
        if self._closing:
            return
        if generation != self._report_audit_generation:
            return
        self._set_status(f"Citation audit {error.category}: {error.message}", error=True)

    @Slot()
    def _report_audit_thread_finished(self) -> None:
        if not self._complete_worker_lifecycle("_report_audit_thread", "_report_audit_worker"):
            return
        if not self._closing and hasattr(self, "report_verify_button"):
            self.report_verify_button.setEnabled(True)

    def set_report(self, payload: dict) -> None:
        """Render a ReportPack. Export writes this payload, not a second composition."""
        self._report_payload = payload
        subject = payload.get("subject") or {}
        names = [
            str(item.get("name") or item.get("well_id") or "")
            for item in subject.get("subjects") or []
        ]
        who = ", ".join(names) or str(subject.get("name") or subject.get("id") or "")
        self.report_header.setText(
            f"Report {payload.get('schema')} · {payload.get('mode')} · {who} · "
            f"identity {payload.get('identity')}"
        )
        section_lines = [
            f"{section.get('section_id')}: {section.get('state')}"
            for section in payload.get("sections") or []
        ]
        self.report_sections.setText("Sections: " + ", ".join(section_lines))
        limitations = payload.get("limitations") or []
        self.report_limitations.setText(
            "Limitations: " + ", ".join(str(item) for item in limitations)
            if limitations
            else "Limitations: none"
        )
        exhibits = list(payload.get("exhibits") or [])
        self._report_exhibits = {str(item.get("exhibit_id")): item for item in exhibits}
        self.report_chart_selector.blockSignals(True)
        self.report_chart_selector.clear()
        for item in exhibits:
            self.report_chart_selector.addItem(
                f"{item.get('title')} [{item.get('state')}]",
                item.get("exhibit_id"),
            )
        preferred = next(
            (index for index, item in enumerate(exhibits) if item.get("state") == "RENDERED"), 0
        )
        if exhibits:
            self.report_chart_selector.setCurrentIndex(preferred)
            self._show_report_exhibit(str(exhibits[preferred].get("exhibit_id") or ""))
        self.report_chart_selector.blockSignals(False)
        self._report_audit = None
        self._report_audit_generation = getattr(self, "_report_audit_generation", 0) + 1
        self._show_report_lineage(payload, None)
        self._set_status(f"Report loaded ({payload.get('mode')}).")

    @Slot(int)
    def _report_chart_changed(self, index: int) -> None:
        if index < 0:
            return
        self._show_report_exhibit(str(self.report_chart_selector.itemData(index) or ""))

    def _show_report_exhibit(self, exhibit_id: str) -> None:
        exhibit = self._report_exhibits.get(exhibit_id)
        if exhibit is None:
            self.report_chart.set_exhibit(None)
            self.report_chart_state.setText("Chart state: —")
            return
        self.report_chart.set_exhibit(exhibit)
        self.report_chart_state.setText(
            f"Chart state: {exhibit.get('state')}. {exhibit.get('reason') or ''}"
        )

    @Slot()
    def _export_report_dialog(self) -> None:
        if not self._report_payload:
            self._set_status("Build a report before exporting.", error=True)
            return
        path, _selected = QFileDialog.getSaveFileName(
            self,
            "Export HTML report",
            "report.html",
            "HTML (*.html)",
        )
        if not path:
            return
        try:
            self.export_loaded_report(path)
        except Exception as exc:  # noqa: BLE001 - export must not crash the window
            self._set_status(f"Export failed: {exc}", error=True)

    def export_loaded_report(self, path: str) -> str:
        """Write the loaded report with the canonical HTML renderer. No second query."""
        if not self._report_payload:
            raise ValidationError("no report is loaded", hint="build a report before exporting")
        write_report_html(path, self._report_payload, audit=getattr(self, "_report_audit", None))
        return str(self._report_payload.get("identity") or "")

    @Slot(object)
    def _review_failed(self, error: WorkerError) -> None:
        if self._closing:
            return
        self._set_status(f"{error.category.title()} error: {error.message}", error=True)
        detail = error.message + (f"\n\nHint: {error.hint}" if error.hint else "")
        self.banner.setText(detail)
        self.banner.setObjectName("warningBanner")
        self.banner.setVisible(True)

    @Slot()
    def _review_thread_finished(self) -> None:
        if (
            self._complete_worker_lifecycle("_review_thread", "_review_worker")
            and not self._closing
        ):
            self._set_busy(False)

    # -- rendering --------------------------------------------------------
    def set_review(self, review: DomainReview) -> None:
        """Render a complete service result without reinterpreting it."""
        self._review = review
        request = review.request
        with QSignalBlocker(self.lifecycle_combo):
            index = self.lifecycle_combo.findData(request.get("lifecycle", "current"))
            if index >= 0:
                self.lifecycle_combo.setCurrentIndex(index)

        subject = review.subject
        for key, payload_key in (
            ("well", "well"),
            ("field", "field"),
            ("project", "project"),
            ("company", "company"),
        ):
            value = subject.get(payload_key) or {}
            self.overview_identity[key].setText(str(value.get("name") or "—"))
        self.overview_identity["well_id"].setText(str((subject.get("well") or {}).get("id") or "—"))
        schema = (
            self.controller.workspace.migration.to_dict() if self.controller.workspace else None
        )
        self.overview_identity["schema"].setText(_value_text(schema))

        count_text = (
            f"Mode: {request.get('lifecycle', 'current').upper()}   ·   "
            f"Records: {review.record_count}   ·   Sections: {len(review.sections)}   ·   "
            f"Conflicts: {len(review.conflicts)}   ·   Relations: {len(review.relations)}   ·   "
            f"Plan/actual rows: {len(review.plan_actual)}"
        )
        engineering = self._engineering_summary()
        if engineering:
            count_text += "   ·   " + engineering
        self.overview_counts.setText(count_text)
        self.observations_model.set_rows(
            [{"key": key, "value": value} for key, value in sorted(review.observations.items())]
        )
        self.sections_model.set_rows(review.sections)
        self.plan_model.set_rows(review.plan_actual)
        self.records_model.set_records(review.records)
        self.history_model.set_records([record for record in review.records if not record.current])
        self._refresh_record_filters(review.records)
        self._refresh_dashboard()
        self._set_evidence(review)
        self._set_conflicts(review.conflicts)
        self.relations_model.set_rows(review.relations)
        self.calculations_model.set_rows(self._calculation_rows(review.records))
        self._clear_detail_views()

        if review.truncated:
            self.banner.setText(
                "Review result is truncated. Some domain groups may contain additional records; "
                "the service returned the stable bounded prefix."
            )
            self.banner.setObjectName("warningBanner")
            self.banner.setVisible(True)
        else:
            self.banner.clear()
            self.banner.setVisible(False)

    def _refresh_record_filters(self, records: Sequence[ReviewRecord]) -> None:
        self.record_type_filter.blockSignals(True)
        self.record_status_filter.blockSignals(True)
        self.record_type_filter.clear()
        self.record_status_filter.clear()
        self.record_type_filter.addItem("All types")
        self.record_status_filter.addItem("All statuses")
        self.record_type_filter.addItems(sorted({record.record_type for record in records}))
        self.record_status_filter.addItems(
            sorted({record.status for record in records if record.status})
        )
        self.record_type_filter.blockSignals(False)
        self.record_status_filter.blockSignals(False)
        self._record_filters_changed()

    def _set_evidence(self, review: DomainReview) -> None:
        rows = [
            {
                "record_type": record.record_type,
                "record_id": record.record_id,
                "provenance_count": len(record.provenance),
                "evidence_count": len(record.evidence),
                "source_path": str(
                    ((record.data.get("source_navigation") or [{}])[0]).get("source_path") or ""
                ),
                "citation_audit": record.verification.citation_audit,
            }
            for record in review.records
            if record.provenance or record.evidence
        ]
        self.evidence_model.set_rows(rows)
        self._set_source_navigation(None)
        audit = review.citation_audit
        if audit is None:
            self.evidence_summary.setText(
                "Citation audit not run. Select Verify citations to re-read recorded source files."
            )
            self.audit_model.set_rows([])
            return
        counts = audit.get("counts") or {}
        self.evidence_summary.setText(
            "Citation audit completed: "
            + ", ".join(
                f"{key}={counts.get(key, 0)}"
                for key in ("MATCH", "MISMATCH", "UNREADABLE", "NOT_CHECKABLE")
            )
            + f"   · all_verified={audit.get('all_verified')}"
        )
        self.audit_model.set_rows(audit.get("checks") or [])

    def _evidence_selection_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        payload = self.evidence_model.row_payload(current.row()) if current.isValid() else None
        record = None
        if payload is not None and self._review is not None:
            record = next(
                (
                    item
                    for item in self._review.records
                    if item.record_type == str(payload.get("record_type") or "")
                    and item.record_id == str(payload.get("record_id") or "")
                ),
                None,
            )
        self._set_source_navigation(record)

    def _set_source_navigation(self, record: ReviewRecord | None) -> None:
        self._selected_source_path = ""
        navigation = record.data.get("source_navigation") if record is not None else ()
        entries = [entry for entry in (navigation or ()) if isinstance(entry, Mapping)]
        entry = next((item for item in entries if item.get("source_path")), None)
        if entry is None:
            self.source_navigation_label.setText(
                "No recorded source path is available for this evidence row."
            )
            self.open_source_button.setEnabled(False)
            return
        raw_path = str(entry.get("source_path") or "").strip()
        path = Path(raw_path).expanduser()
        if not path.is_absolute() and self.controller.workspace is not None:
            path = Path(self.controller.workspace.root) / path
        self._selected_source_path = str(path)
        locator = _value_text(entry.get("locator")) if entry.get("locator") else "—"
        self.source_navigation_label.setText(
            f"{path}   ·   locator: {locator}   ·   version: {entry.get('document_version_id') or '—'}"
        )
        self.open_source_button.setEnabled(True)

    @Slot()
    def open_selected_source(self) -> None:
        if not self._selected_source_path:
            self._set_status("No recorded source is selected.", error=True)
            return
        path = Path(self._selected_source_path)
        if not path.is_file():
            self._set_status(
                f"Recorded source is unavailable: {path}",
                error=True,
            )
            self.banner.setText(
                "The calculation/review kept the source citation, but the cited file is not present at "
                f"{path}. No replacement or recalculation was attempted."
            )
            self.banner.setObjectName("warningBanner")
            self.banner.setVisible(True)
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self._set_status(
                f"The operating system could not open recorded source: {path}", error=True
            )

    def _set_conflicts(self, conflicts: Sequence[ReviewConflict]) -> None:
        self.conflicts_model.set_rows(
            [
                {
                    "conflict_id": conflict.conflict_id,
                    "lookup_key": conflict.lookup_key,
                    "property_name": conflict.property_name,
                    "status": conflict.status,
                    "current": conflict.current,
                    "candidate_count": len(conflict.candidates),
                }
                for conflict in conflicts
            ]
        )

    @staticmethod
    def _calculation_rows(records: Sequence[ReviewRecord]) -> list[dict[str, Any]]:
        rows = []
        for record in records:
            if record.record_type != "calculation":
                continue
            data = record.data
            rows.append(
                {
                    "record_id": record.record_id,
                    "method_id": data.get("method_id"),
                    "method_version": data.get("method_version"),
                    "calculation_type": data.get("calculation_type"),
                    "status": record.status,
                    "current": record.current,
                    "indexed_inputs": len(data.get("indexed_inputs") or []),
                    "outputs": data.get("outputs"),
                    "execution": data.get("calculation_classification") or "NOT_ASSESSED",
                    "dependency": (data.get("dependency_impact") or {}).get("counts") or {},
                    "reproducibility": record.verification.reproducibility,
                }
            )
        return rows

    @Slot()
    def run_calculation(self) -> None:
        if self._closing:
            return
        """Start the sole executable calculation only after an explicit UI confirmation."""
        if (
            self._calculation_thread is not None
            or self._review_thread is not None
            or self._action_thread is not None
        ):
            return
        well_id = str(self.well_combo.currentData() or "")
        actor = self.calculation_actor_input.text().strip()
        if not well_id:
            self._set_status("Select a well before executing a calculation.", error=True)
            return
        if not actor:
            self._set_status("An explicit calculation actor is required.", error=True)
            self.calculation_actor_input.setFocus()
            return
        if not self.calculation_confirm.isChecked():
            self._set_status(
                "Check the explicit execution confirmation; review itself never calculates.",
                error=True,
            )
            return
        thread = QThread(self)
        worker = CalculationWorker(
            self.controller,
            well_id,
            actor,
            self.calculation_supersedes_input.text().strip(),
            parent=None,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._calculation_succeeded)
        worker.failed.connect(self._calculation_failed)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        self._calculation_thread = thread
        self._calculation_worker = worker
        self._track_worker_lifecycle(
            "_calculation_thread",
            "_calculation_worker",
            thread,
            worker,
            self._calculation_thread_finished,
        )
        self._set_busy(True)
        self._set_status(f"Executing NPT roll-up for {self.well_combo.currentText()}…")
        thread.start()

    @Slot(object)
    def _calculation_succeeded(self, result: NptRollupResult) -> None:
        if self._closing:
            return
        self.calculation_result_label.setText(
            f"Stored calculation {result.calculation_id} "
            f"({'new' if result.created else 'unchanged'}): "
            f"{result.value if result.value is not None else '—'} {result.unit or '—'}; "
            f"method {result.method_id} v{result.method_version}, revision {result.revision}."
        )
        self.banner.clear()
        self.banner.setVisible(False)
        self._set_status("Calculation completed; reloading authoritative review…")
        self.request_review(verify_citations=False)

    @Slot(object)
    def _calculation_failed(self, error: WorkerError) -> None:
        if self._closing:
            return
        self._set_status(f"{error.category.title()} error: {error.message}", error=True)
        self.calculation_result_label.setText(
            error.message + (f" Hint: {error.hint}" if error.hint else "")
        )
        self.banner.setText(
            "Calculation was not executed or stored. No review, indexing, or stale-state path retries it."
        )
        self.banner.setObjectName("warningBanner")
        self.banner.setVisible(True)

    @Slot()
    def _calculation_thread_finished(self) -> None:
        if (
            self._complete_worker_lifecycle("_calculation_thread", "_calculation_worker")
            and not self._closing
        ):
            self._set_busy(False)

    # -- operator intake ---------------------------------------------------
    def _choose_intake_files(self) -> None:
        paths, _selected = QFileDialog.getOpenFileNames(
            self,
            "Select source documents",
            "",
            "Supported documents (*.pdf *.xlsx *.xlsm *.docx *.csv *.txt);;All files (*)",
        )
        if not paths:
            return
        self._start_intake_operation("enqueue", paths=paths, actor=self.intake_actor_input.text())

    def _selected_intake_item(self) -> str:
        row = self.intake_table.currentRow()
        item = self.intake_table.item(row, 0) if row >= 0 else None
        return str(item.data(Qt.ItemDataRole.UserRole) or "") if item is not None else ""

    def _intake_selection_changed(self) -> None:
        self._selected_intake_id = self._selected_intake_item()
        status = self._intake_status_by_id.get(self._selected_intake_id, "")
        enabled = bool(self._selected_intake_id) and self.controller.workspace is not None
        self.intake_preview_button.setEnabled(enabled)
        self.intake_review_button.setEnabled(enabled and status == "QUEUED")
        self.intake_reject_button.setEnabled(enabled and status == "QUEUED")
        self.intake_register_button.setEnabled(enabled and status == "REVIEWED")

    def _refresh_intake_queue(self) -> None:
        self._start_intake_operation("list")

    def _mark_intake_reviewed(self) -> None:
        self._decide_selected_intake("REVIEWED")

    def _reject_selected_intake(self) -> None:
        self._decide_selected_intake("REJECTED")

    def _preview_selected_intake(self) -> None:
        item_id = self._selected_intake_item()
        if item_id:
            self._start_intake_operation("preview", item_id=item_id)

    def _register_selected_intake(self) -> None:
        item_id = self._selected_intake_item()
        if not item_id:
            return
        self._start_intake_operation(
            "register",
            item_id=item_id,
            actor=self.intake_actor_input.text(),
            reason=self.intake_reason_input.text(),
            well_id=str(self.well_combo.currentData() or ""),
        )

    def _decide_selected_intake(self, decision: str) -> None:
        item_id = self._selected_intake_item()
        if not item_id:
            return
        self._start_intake_operation(
            "decide",
            item_id=item_id,
            decision=decision,
            actor=self.intake_actor_input.text(),
            reason=self.intake_reason_input.text(),
        )

    def _start_intake_operation(self, operation: str, **payload: Any) -> None:
        if self._closing:
            return
        if self.controller.workspace is None:
            self._set_status("Open a workspace before using the intake queue.", error=True)
            return
        if self._intake_thread is not None:
            self._set_status("An intake operation is already running.", error=True)
            return
        self._active_intake_operation = operation
        self.intake_add_button.setEnabled(False)
        self.intake_refresh_button.setEnabled(False)
        self.intake_preview_button.setEnabled(False)
        self.intake_review_button.setEnabled(False)
        self.intake_reject_button.setEnabled(False)
        self.intake_register_button.setEnabled(False)
        thread = QThread(self)
        worker = IntakeWorker(self.controller, operation, payload)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._intake_succeeded)
        worker.failed.connect(self._intake_failed)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        self._intake_thread = thread
        self._intake_worker = worker
        self._track_worker_lifecycle(
            "_intake_thread", "_intake_worker", thread, worker, self._intake_thread_finished
        )
        thread.start()

    @Slot(str, object)
    def _intake_succeeded(self, operation: str, result: object) -> None:
        if self._closing:
            return
        from dataclasses import asdict

        if operation == "list":
            items = result
            self.intake_table.setRowCount(0)
            self._intake_status_by_id = {item.id: item.status for item in items}
            for row_index, item in enumerate(items):
                self.intake_table.insertRow(row_index)
                values = (
                    item.filename,
                    item.extension,
                    str(item.size_bytes),
                    item.sha256,
                    item.status,
                    item.enqueued_by,
                )
                for column, value in enumerate(values):
                    cell = QTableWidgetItem(value)
                    if column == 0:
                        cell.setData(Qt.ItemDataRole.UserRole, item.id)
                    self.intake_table.setItem(row_index, column, cell)
            self._set_status(f"Intake queue contains {len(items)} item(s).")
        elif operation == "enqueue":
            self._set_status(f"Intake processed {len(result)} file selection(s).")
            self._pending_intake_refresh = True
        elif operation == "preview":
            _fill_tree(self.intake_preview_tree, asdict(result))
            self._set_status("Preview completed locally; no document or domain row was written.")
        elif operation == "decide":
            _fill_tree(self.intake_preview_tree, None)
            self._set_status(f"Intake item disposition recorded as {result.status}.")
            self._pending_intake_refresh = True
        elif operation == "register":
            _fill_tree(self.intake_preview_tree, result.to_dict())
            self._set_status(f"Registered as {result.classification}; promotion was not run.")
            self._pending_intake_refresh = True
            QTimer.singleShot(0, self._load_current_review)

    @Slot(str, object)
    def _intake_failed(self, operation: str, error: object) -> None:
        if self._closing:
            return
        message = str(getattr(error, "message", error))
        self._set_status(f"Intake {operation} failed: {message}", error=True)

    @Slot()
    def _intake_thread_finished(self) -> None:
        if not self._complete_worker_lifecycle("_intake_thread", "_intake_worker"):
            return
        if self._closing:
            self._pending_intake_refresh = False
            return
        for widget_name in (
            "intake_add_button",
            "intake_refresh_button",
            "intake_register_button",
        ):
            widget = getattr(self, widget_name, None)
            if widget is not None:
                widget.setEnabled(self.controller.workspace is not None)
        self._intake_selection_changed()
        pending_refresh = self._pending_intake_refresh
        self._pending_intake_refresh = False
        self.intake_operation_finished.emit()
        if pending_refresh:
            QTimer.singleShot(0, self._start_pending_intake_refresh)

    def _start_pending_intake_refresh(self) -> None:
        if self._closing:
            self._pending_intake_refresh = False
            return
        if self._intake_thread is not None:
            self._pending_intake_refresh = True
            return
        self._start_intake_operation("list")

    # -- DDR authoring workspace ------------------------------------------
    def _refresh_ddr_reports(self) -> None:
        well_id = str(self.well_combo.currentData() or "")
        if self.controller.workspace is None or not well_id:
            self.ddr_table.setRowCount(0)
            self._ddr_records_by_id = {}
            self._ddr_set_record(None)
            return
        self._start_ddr_operation("list", well_id=well_id, include_history=True)

    def _start_ddr_operation(self, operation: str, **payload: Any) -> None:
        if self._closing:
            return
        if self.controller.workspace is None:
            self._set_status("Open a workspace before using Daily DDR.", error=True)
            return
        if self._ddr_thread is not None:
            self._set_status("A DDR authoring action is already running.", error=True)
            return
        self._active_ddr_operation = operation
        for name in (
            "ddr_new_button",
            "ddr_create_button",
            "ddr_save_button",
            "ddr_submit_button",
            "ddr_revision_button",
            "ddr_refresh_button",
            "ddr_add_activity_button",
            "ddr_remove_activity_button",
        ):
            getattr(self, name).setEnabled(False)
        thread = QThread(self)
        worker = DdrWorker(self.controller, operation, payload)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._ddr_succeeded)
        worker.failed.connect(self._ddr_failed)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        self._ddr_thread = thread
        self._ddr_worker = worker
        self._track_worker_lifecycle(
            "_ddr_thread", "_ddr_worker", thread, worker, self._ddr_thread_finished
        )
        self._ddr_update_controls()
        thread.start()

    @Slot(str, object)
    def _ddr_succeeded(self, operation: str, result: object) -> None:
        if self._closing:
            return
        if operation == "list":
            records = tuple(result)
            self._ddr_records_by_id = {str(item["report_id"]): dict(item) for item in records}
            self.ddr_table.setRowCount(0)
            for row_index, record in enumerate(records):
                self.ddr_table.insertRow(row_index)
                values = (
                    record.get("report_date_text") or record.get("report_date") or "—",
                    record.get("report_number") or "—",
                    record.get("shift") or "—",
                    f"{record.get('revision_number', 1)}",
                    record.get("status") or "—",
                    record.get("authoring_state") or "—",
                )
                for column, value in enumerate(values):
                    cell = QTableWidgetItem(str(value))
                    if column == 0:
                        cell.setData(Qt.ItemDataRole.UserRole, str(record["report_id"]))
                    self.ddr_table.setItem(row_index, column, cell)
            selected = self._selected_ddr_id
            target_row = next(
                (
                    row
                    for row in range(self.ddr_table.rowCount())
                    if str(self.ddr_table.item(row, 0).data(Qt.ItemDataRole.UserRole) or "")
                    == selected
                ),
                0 if self.ddr_table.rowCount() else -1,
            )
            if target_row >= 0:
                self.ddr_table.setCurrentCell(target_row, 0)
                self._ddr_selection_changed()
            else:
                self._ddr_set_record(None)
            self._set_status(f"Daily DDR workspace loaded {len(records)} report revision(s).")
            return
        if operation in {"create", "save", "submit", "revision"}:
            if operation == "create":
                self._ddr_new_draft_mode = False
                self._set_busy(self._global_busy)
            self._ddr_set_record(dict(result))
            self._selected_ddr_id = str(result["report_id"])
            self._pending_ddr_refresh = True
            if operation == "submit":
                self._set_status(
                    "DDR submitted. Candidate operations are linked; no row was auto-confirmed."
                )
                QTimer.singleShot(0, self._load_current_review)
            elif operation == "revision":
                self._set_status(
                    f"Revision {result['revision_number']} created as a draft; the prior revision remains historical."
                )
            else:
                self._set_status(
                    f"DDR draft {result['report_id']} saved (revision {result['revision_number']})."
                )

    @Slot(str, object)
    def _ddr_failed(self, operation: str, error: object) -> None:
        if self._closing:
            return
        message = str(getattr(error, "message", error))
        self._set_status(f"Daily DDR {operation} failed: {message}", error=True)

    @Slot()
    def _ddr_thread_finished(self) -> None:
        if not self._complete_worker_lifecycle("_ddr_thread", "_ddr_worker"):
            return
        if self._closing:
            self._pending_ddr_refresh = False
            return
        self._ddr_update_controls()
        pending_refresh = self._pending_ddr_refresh
        self._pending_ddr_refresh = False
        self.ddr_operation_finished.emit()
        if pending_refresh:
            QTimer.singleShot(0, self._start_pending_ddr_refresh)

    def _start_pending_ddr_refresh(self) -> None:
        if self._closing:
            self._pending_ddr_refresh = False
            return
        if self._ddr_thread is not None:
            self._pending_ddr_refresh = True
            return
        self._refresh_ddr_reports()

    def _ddr_selected_report_id(self) -> str:
        row = self.ddr_table.currentRow()
        cell = self.ddr_table.item(row, 0) if row >= 0 else None
        return str(cell.data(Qt.ItemDataRole.UserRole) or "") if cell else ""

    def _ddr_selection_changed(self) -> None:
        report_id = self._ddr_selected_report_id()
        self._selected_ddr_id = report_id
        record = self._ddr_records_by_id.get(report_id)
        self._ddr_set_record(record)

    def _ddr_set_record(self, record: dict[str, Any] | None) -> None:
        self._selected_ddr_record = dict(record) if record else None
        self._ddr_comparison_export_payload = None
        self.ddr_compare_export_button.setEnabled(False)
        self.ddr_compare_tree.clear()
        if record is None:
            self.ddr_date_input.clear()
            self.ddr_number_input.clear()
            self.ddr_shift_input.clear()
            self.ddr_summary_input.clear()
            self.ddr_activities_table.setRowCount(0)
            self._ddr_update_controls()
            return
        self.ddr_date_input.setText(
            str(record.get("report_date_text") or record.get("report_date") or "")
        )
        self.ddr_number_input.setText(str(record.get("report_number") or ""))
        self.ddr_shift_input.setText(str(record.get("shift") or ""))
        self.ddr_summary_input.setPlainText(str(record.get("summary") or ""))
        self.ddr_activities_table.setRowCount(0)
        for activity in record.get("activities") or ():
            row = self.ddr_activities_table.rowCount()
            self.ddr_activities_table.insertRow(row)
            selector = QComboBox(self.ddr_activities_table)
            selector.addItems(self.controller.ddr_operation_types())
            selector.setCurrentText(str(activity.get("operation_type") or ""))
            self.ddr_activities_table.setCellWidget(row, 0, selector)
            for column, key in ((1, "label"), (2, "description"), (3, "period_text")):
                self.ddr_activities_table.setItem(
                    row, column, QTableWidgetItem(str(activity.get(key) or ""))
                )
        self._ddr_update_controls()

    def _ddr_compare_selected_revision(self) -> None:
        """Render an exact, read-only diff against the named predecessor."""
        current = self._selected_ddr_record or {}
        parent_id = str(current.get("supersedes_report_id") or "")
        previous = self._ddr_records_by_id.get(parent_id)
        self._ddr_comparison_export_payload = None
        self.ddr_compare_export_button.setEnabled(False)
        self.ddr_compare_tree.clear()
        if not parent_id:
            QTreeWidgetItem(
                self.ddr_compare_tree,
                ["Comparison unavailable", "This report has no recorded predecessor."],
            )
            self._set_status("No predecessor is recorded for this DDR revision.", error=True)
            return
        if previous is None:
            QTreeWidgetItem(
                self.ddr_compare_tree,
                ["Comparison unavailable", f"Predecessor {parent_id} is not in loaded history."],
            )
            self._set_status(
                "The named predecessor is missing from loaded history; no comparison was inferred.",
                error=True,
            )
            return

        comparison = compare_ddr_revisions(previous, current)
        self._ddr_comparison_export_payload = ddr_comparison_export_payload(
            previous, current, comparison
        )
        self.ddr_compare_export_button.setEnabled(True)
        before = comparison["previous"]
        after = comparison["successor"]
        root = QTreeWidgetItem(
            self.ddr_compare_tree,
            [
                "Read-only revision comparison — not an approval",
                f"{before.get('report_id')} (rev {before.get('revision_number')}) → "
                f"{after.get('report_id')} (rev {after.get('revision_number')}); "
                f"comparison={comparison.get('status')}",
            ],
        )
        QTreeWidgetItem(
            root,
            [
                "Review state (display only)",
                f"predecessor={before.get('status')}/{before.get('authoring_state')}; "
                f"successor={after.get('status')}/{after.get('authoring_state')}; "
                "approval was not evaluated",
            ],
        )
        if comparison.get("status") == "AMBIGUOUS":
            QTreeWidgetItem(
                root,
                [
                    "Alignment warning",
                    "Some activity identity cannot be established from exact authored content; "
                    "no pairing was guessed.",
                ],
            )
        field_group = QTreeWidgetItem(root, ["Authored fields", ""])
        for change in comparison["fields"]:
            field = QTreeWidgetItem(
                field_group, [str(change["field"]), str(change["status"]).lower()]
            )
            QTreeWidgetItem(field, ["predecessor", _value_text(change["previous"])])
            QTreeWidgetItem(field, ["successor", _value_text(change["successor"])])

        activity_diff = comparison["activities"]
        counts = activity_diff.get("counts") or {}
        activity_group = QTreeWidgetItem(
            root,
            [
                "Activities (authored order; no calculation)",
                ", ".join(f"{key}={value}" for key, value in counts.items())
                or str(activity_diff.get("status", "unknown")),
            ],
        )
        QTreeWidgetItem(
            activity_group,
            [
                "Authored positions",
                f"predecessor={_sequence_preview(activity_diff.get('predecessor_order', []))}; "
                f"successor={_sequence_preview(activity_diff.get('successor_order', []))}",
            ],
        )
        changes = activity_diff.get("items") or []
        # Bound the tree below the authoring service's 200-activity maximum so
        # valid revisions can exercise the exact omitted-item indicator.
        display_limit = 150

        def add_side(parent: Any, label: str, value: Any, positions: Any) -> None:
            if isinstance(value, Mapping):
                _add_tree_value(parent, label, value)
                return
            if isinstance(value, Sequence) and not isinstance(value, str | bytes):
                group = QTreeWidgetItem(parent, [label, f"{len(value)} activity row(s)"])
                for index, row in enumerate(value):
                    if isinstance(row, Mapping):
                        position = positions[index] if index < len(positions) else "?"
                        _add_tree_value(group, f"position {position}", row)
                    else:
                        QTreeWidgetItem(
                            group, ["Malformed activity", "a non-object row was omitted"]
                        )

        for change in changes[:display_limit]:
            previous_positions = change.get("previous_positions") or []
            successor_positions = change.get("successor_positions") or []
            activity_item = QTreeWidgetItem(
                activity_group,
                [
                    f"activity positions {previous_positions or '—'} → {successor_positions or '—'}",
                    str(change.get("status", "")).lower(),
                ],
            )
            if change.get("reason"):
                QTreeWidgetItem(activity_item, ["alignment detail", str(change["reason"])])
            if change.get("changed_fields"):
                QTreeWidgetItem(
                    activity_item,
                    ["changed authored fields", ", ".join(change["changed_fields"])],
                )
            prior = change.get("previous")
            next_value = change.get("successor")
            if change.get("status") == "UNCHANGED":
                add_side(activity_item, "operator-authored text", next_value, successor_positions)
            elif change.get("status") == "AMBIGUOUS":
                add_side(activity_item, "predecessor candidate rows", prior, previous_positions)
                add_side(activity_item, "successor candidate rows", next_value, successor_positions)
            else:
                add_side(activity_item, "predecessor operator text", prior, previous_positions)
                add_side(activity_item, "successor operator text", next_value, successor_positions)
        if len(changes) > display_limit:
            omitted = len(changes) - display_limit
            QTreeWidgetItem(
                activity_group,
                ["Display limit", f"{omitted} comparison item(s) not expanded"],
            )
        if comparison.get("issues"):
            issues = QTreeWidgetItem(root, ["History diagnostics", "malformed or incomplete data"])
            for issue in comparison["issues"]:
                QTreeWidgetItem(issues, ["warning", str(issue)])

        provenance = QTreeWidgetItem(
            root, ["Authored provenance (declared metadata; not authentication)", ""]
        )
        provenance_keys = (
            "source_kind",
            "action",
            "actor",
            "reason",
            "at",
            "revision_number",
            "sequence",
        )

        def add_provenance_event(parent: Any, event: Mapping[str, Any]) -> None:
            visible = {key: event[key] for key in provenance_keys if key in event}
            _add_tree_value(parent, "event", visible)

        for label, record in (("predecessor", previous), ("successor", current)):
            revision_provenance = QTreeWidgetItem(provenance, [label, ""])
            events = record.get("provenance") or ()
            if isinstance(events, Sequence) and not isinstance(events, str | bytes):
                for entry in events[:250]:
                    if isinstance(entry, Mapping):
                        add_provenance_event(revision_provenance, entry)
                    else:
                        QTreeWidgetItem(
                            revision_provenance,
                            ["Malformed provenance", "a non-object event was omitted"],
                        )
                if len(events) > 250:
                    QTreeWidgetItem(
                        revision_provenance,
                        ["Display limit", f"{len(events) - 250} provenance events not expanded"],
                    )
            elif events:
                QTreeWidgetItem(
                    revision_provenance,
                    ["Malformed provenance", "event history is not an ordered list"],
                )
            raw_activities = record.get("activities") or ()
            if not isinstance(raw_activities, Sequence) or isinstance(raw_activities, str | bytes):
                raw_activities = ()
            activity_display_limit = 150
            for activity in raw_activities[:activity_display_limit]:
                if not isinstance(activity, Mapping):
                    continue
                activity_item = QTreeWidgetItem(
                    revision_provenance,
                    [f"activity position {activity.get('sequence', '')}", ""],
                )
                activity_events = activity.get("provenance") or ()
                if isinstance(activity_events, Sequence) and not isinstance(
                    activity_events, str | bytes
                ):
                    for entry in activity_events[:100]:
                        if isinstance(entry, Mapping):
                            add_provenance_event(activity_item, entry)
                        else:
                            QTreeWidgetItem(
                                activity_item,
                                ["Malformed provenance", "a non-object event was omitted"],
                            )
                    if len(activity_events) > 100:
                        QTreeWidgetItem(
                            activity_item,
                            [
                                "Display limit",
                                f"{len(activity_events) - 100} activity events not expanded",
                            ],
                        )
                elif activity_events:
                    QTreeWidgetItem(
                        activity_item,
                        ["Malformed provenance", "event history is not an ordered list"],
                    )
            if len(raw_activities) > activity_display_limit:
                QTreeWidgetItem(
                    revision_provenance,
                    [
                        "Display limit",
                        f"{len(raw_activities) - activity_display_limit} activity provenance entries not expanded",
                    ],
                )
        self.ddr_compare_tree.expandToDepth(2)
        self._set_status(
            "Read-only predecessor/successor comparison rendered; no state was changed and "
            "no approval or engineering value was inferred."
        )

    def _ddr_export_comparison_dialog(self) -> None:
        if self._ddr_comparison_export_payload is None:
            self._set_status("Compare a predecessor and successor before exporting.", error=True)
            return
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Export DDR comparison",
            "ddr-comparison.json",
            "JSON (*.json);;Markdown (*.md)",
        )
        if not path:
            return
        export_format = "json" if selected_filter.startswith("JSON") else "markdown"
        suffixes = {"json": {".json"}, "markdown": {".md", ".markdown"}}
        target = Path(path)
        if target.suffix and target.suffix.lower() not in suffixes[export_format]:
            self._set_status(
                f"Export extension does not match the selected {export_format} format.",
                error=True,
            )
            return
        if not target.suffix:
            target = target.with_suffix(".json" if export_format == "json" else ".md")
        privacy_choice, accepted = QInputDialog.getItem(
            self,
            "Source-path privacy",
            "Choose what the exported comparison contains:",
            [
                "Full fidelity — include recorded local source paths",
                "Shareable copy — redact local source paths",
            ],
            0,
            False,
        )
        if not accepted:
            self._set_status("Comparison export cancelled; no file was written.")
            return
        redact_source_paths = privacy_choice.startswith("Shareable copy")
        overwrite = False
        if target.exists():
            answer = QMessageBox.question(
                self,
                "Replace comparison export?",
                "This file already exists. Replace it with the complete comparison export?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self._set_status("Comparison export cancelled; the existing file was not changed.")
                return
            overwrite = True
        try:
            self.export_ddr_comparison(
                str(target),
                output_format=export_format,
                overwrite=overwrite,
                redact_source_paths=redact_source_paths,
            )
        except (OSError, ValueError, ValidationError) as exc:
            self._set_status(f"DDR comparison export failed: {exc}", error=True)

    def export_ddr_comparison(
        self,
        path: str,
        *,
        output_format: str,
        overwrite: bool = False,
        redact_source_paths: bool = False,
    ) -> str:
        """Atomically export the comparison without querying or mutating DDR state."""
        payload = self._ddr_comparison_export_payload
        if payload is None:
            raise ValidationError(
                "no DDR comparison is loaded", hint="compare revisions before exporting"
            )
        if redact_source_paths:
            payload = redact_ddr_comparison_source_paths(payload)
        written = write_ddr_comparison_export(
            payload, path, output_format=output_format, overwrite=overwrite
        )
        privacy = "redacted shareable copy" if redact_source_paths else "full-fidelity copy"
        self._set_status(
            f"Read-only DDR comparison exported to {written} ({output_format}; {privacy})."
        )
        return str(written)

    def _ddr_update_controls(self) -> None:
        available = self.controller.workspace is not None and bool(self.well_combo.currentData())
        busy = self._ddr_thread is not None
        record = self._selected_ddr_record or {}
        draft = bool(
            record.get("is_current")
            and record.get("authoring_state") == "DRAFT"
            and record.get("status") == "CANDIDATE"
            and not record.get("document_version_id")
        )
        revisable = bool(
            record.get("is_current")
            and record.get("origin") == "MANUAL"
            and not record.get("document_version_id")
            and record.get("authoring_state") == "SUBMITTED"
        )
        editing = draft or self._ddr_new_draft_mode
        self.ddr_new_button.setText("Cancel new draft" if self._ddr_new_draft_mode else "New draft")
        self.ddr_new_button.setEnabled(available and not busy and not self._global_busy)
        self.ddr_create_button.setEnabled(
            available and not busy and not self._global_busy and self._ddr_new_draft_mode
        )
        self.ddr_save_button.setEnabled(available and not busy and draft)
        self.ddr_submit_button.setEnabled(available and not busy and draft)
        self.ddr_revision_button.setEnabled(available and not busy and revisable)
        # Keep the control available when a lineage reference exists but its row is missing;
        # the comparison panel then explains the missing predecessor instead of hiding it.
        has_parent = bool(record.get("supersedes_report_id"))
        self.ddr_compare_button.setEnabled(available and not busy and has_parent)
        self.ddr_compare_export_button.setEnabled(
            available and not busy and self._ddr_comparison_export_payload is not None
        )
        self.ddr_refresh_button.setEnabled(available and not busy and not self._ddr_new_draft_mode)
        self.ddr_add_activity_button.setEnabled(editing and not busy and not self._global_busy)
        self.ddr_remove_activity_button.setEnabled(editing and not busy and not self._global_busy)
        for widget in (self.ddr_date_input, self.ddr_number_input, self.ddr_shift_input):
            widget.setReadOnly(not editing or busy or self._global_busy)
        self.ddr_summary_input.setReadOnly(not editing or busy or self._global_busy)
        self.ddr_activities_table.setEnabled(editing and not busy and not self._global_busy)
        self.ddr_table.setEnabled(available and not busy and not self._ddr_new_draft_mode)

    def _ddr_add_activity_row(self) -> None:
        row = self.ddr_activities_table.rowCount()
        self.ddr_activities_table.insertRow(row)
        selector = QComboBox(self.ddr_activities_table)
        selector.addItems(self.controller.ddr_operation_types())
        self.ddr_activities_table.setCellWidget(row, 0, selector)
        for column in range(1, 4):
            self.ddr_activities_table.setItem(row, column, QTableWidgetItem(""))

    def _ddr_remove_activity_row(self) -> None:
        row = self.ddr_activities_table.currentRow()
        if row >= 0:
            self.ddr_activities_table.removeRow(row)

    def _ddr_collect_activities(self) -> list[dict[str, str]]:
        activities: list[dict[str, str]] = []
        for row in range(self.ddr_activities_table.rowCount()):
            selector = self.ddr_activities_table.cellWidget(row, 0)
            values = [
                self.ddr_activities_table.item(row, column).text()
                if self.ddr_activities_table.item(row, column) is not None
                else ""
                for column in (1, 2, 3)
            ]
            if not any(value.strip() for value in values):
                continue
            activities.append(
                {
                    "operation_type": selector.currentText()
                    if isinstance(selector, QComboBox)
                    else "",
                    "label": values[0],
                    "description": values[1],
                    "period_text": values[2],
                }
            )
        return activities

    def _ddr_values(self) -> dict[str, Any]:
        return {
            "report_date": self.ddr_date_input.text(),
            "report_number": self.ddr_number_input.text(),
            "shift": self.ddr_shift_input.text(),
            "summary": self.ddr_summary_input.toPlainText(),
            "activities": self._ddr_collect_activities(),
            "actor": self.ddr_actor_input.text(),
            "reason": self.ddr_reason_input.text(),
        }

    def _ddr_toggle_new_draft(self) -> None:
        if self._ddr_new_draft_mode:
            self._ddr_new_draft_mode = False
            self._ddr_set_record(None)
            self._set_busy(self._global_busy)
            self._set_status("New DDR draft cancelled; no data was written.")
            return
        record = self._selected_ddr_record or {}
        if record.get("authoring_state") == "DRAFT":
            answer = QMessageBox.question(
                self,
                "Start a new DDR draft?",
                "Unsaved edits in the current draft will be discarded. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._ddr_new_draft_mode = True
        self._selected_ddr_id = ""
        self.ddr_table.clearSelection()
        self.ddr_table.setCurrentCell(-1, -1)
        self._ddr_set_record(None)
        self._set_busy(self._global_busy)
        self._set_status("Enter the report date and authored content, then create the draft.")

    def _ddr_create_draft(self) -> None:
        if not self._ddr_new_draft_mode:
            self._set_status("Select New draft before entering a new DDR.", error=True)
            return
        well_id = str(self.well_combo.currentData() or "")
        if not well_id:
            self._set_status("Select a well before creating a DDR draft.", error=True)
            return
        self._start_ddr_operation("create", well_id=well_id, **self._ddr_values())

    def _ddr_save_draft(self) -> None:
        record = self._selected_ddr_record
        if not record:
            return
        values = self._ddr_values()
        values["expected_updated_at"] = str(record.get("updated_at") or "")
        self._start_ddr_operation("save", report_id=str(record["report_id"]), values=values)

    def _ddr_submit(self) -> None:
        record = self._selected_ddr_record
        if not record:
            return
        self._start_ddr_operation(
            "submit",
            report_id=str(record["report_id"]),
            values={
                "expected_updated_at": str(record.get("updated_at") or ""),
                "actor": self.ddr_actor_input.text(),
                "reason": self.ddr_reason_input.text(),
            },
        )

    def _ddr_create_revision(self) -> None:
        record = self._selected_ddr_record
        if not record:
            return
        self._start_ddr_operation(
            "revision",
            report_id=str(record["report_id"]),
            values={
                "expected_updated_at": str(record.get("updated_at") or ""),
                "actor": self.ddr_actor_input.text(),
                "reason": self.ddr_reason_input.text(),
            },
        )

    @property
    def navigation_mode(self) -> str:
        """The mode this window was constructed with (``focused`` or ``full``)."""
        return self._navigation_mode

    def visible_navigation_labels(self) -> tuple[str, ...]:
        """The labels actually exposed in the left-hand navigation list."""
        return tuple(self.navigation.item(row).text() for row in range(self.navigation.count()))

    # -- selection/filter helpers -----------------------------------------
    @Slot(int)
    def _navigation_changed(self, index: int) -> None:
        item = self.navigation.item(index)
        if item is None:
            return
        page_index = int(item.data(Qt.ItemDataRole.UserRole))
        label = item.text()
        if 0 <= page_index < self.pages.count():
            self.pages.setCurrentIndex(page_index)
            if label == "Overview":
                self._refresh_dashboard()
            if label == "Well Workspace":
                self._refresh_well_workspace()
            if label == "Operations & NPT":
                self._refresh_operations()
            if label == "Trajectory":
                self.trajectory_page.refresh()
            if label == "Mud Engineering":
                self.mud_engineering_page.refresh()
            if label == "Mud Program & Hydraulics":
                self.engineering_design_page.refresh_wells()
            if label == "Engineering Modules":
                self._refresh_engineering_modules()
            if label == "Planning & Offsets":
                self._refresh_planning()
            if label == "Calculations":
                self._refresh_calculation_gates()
            if label == "Analytics":
                self._refresh_analytics()
            if label == "Document Center":
                self._refresh_documents()
            if label == "Search":
                self._refresh_search_wells()
            if label == "AI Copilot":
                self._refresh_copilot_wells()
            if label == "Import & Export":
                self._refresh_io_wells()
            if label == "Daily DDR" and not self._ddr_new_draft_mode:
                self._refresh_ddr_reports()

    @Slot()
    def _record_filters_changed(self) -> None:
        type_value = self.record_type_filter.currentText()
        status_value = self.record_status_filter.currentText()
        state_value = self.record_state_filter.currentText()
        self.records_proxy.set_record_type("" if type_value.startswith("All") else type_value)
        self.records_proxy.set_status("" if status_value.startswith("All") else status_value)
        self.records_proxy.set_state("" if state_value == "All" else state_value)
        self.records_proxy.set_text(self.record_text_filter.text())

    @Slot(QModelIndex, QModelIndex)
    def _section_selection_changed(self, _current: QModelIndex, _previous: QModelIndex) -> None:
        """Render the row selected by either the current index or row selection."""
        self._render_selected_section()

    @Slot(object, object)
    def _section_rows_selection_changed(self, _selected: object, _deselected: object) -> None:
        """Keep programmatic row selection and user selection on the same read path."""
        self._render_selected_section()

    def _render_selected_section(self) -> None:
        # currentChanged and selectionChanged can arrive in either order during one
        # programmatic selectRow()/sort/reset, and each intermediate state is a valid
        # but transient snapshot.  Render the current state synchronously (so the
        # detail tree is correct immediately, not only after the event loop turns)
        # and additionally schedule one trailing coalesced render, so the final
        # selection state is always applied even if a signal pair is still in flight.
        self._render_selected_section_now()
        if self._section_render_pending:
            return
        self._section_render_pending = True
        QTimer.singleShot(0, self._render_selected_section_now)

    def _render_selected_section_now(self) -> None:
        self._section_render_pending = False
        selection = self.sections_table.selectionModel()
        selected_rows = selection.selectedRows()
        if len(selected_rows) != 1:
            _fill_tree(self.sections_detail, None)
            return
        current = selection.currentIndex()
        selected = (
            current
            if current.isValid() and current.row() == selected_rows[0].row()
            else selected_rows[0]
        )
        _fill_tree(self.sections_detail, self.sections_model.row_payload(selected.row()))

    @Slot(QModelIndex, QModelIndex)
    def _record_selection_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if not current.isValid():
            self._selected_record = None
            _fill_tree(self.record_detail, None)
            self._set_record_actions(())
            return
        source_index = self.records_proxy.mapToSource(current)
        record = self.records_model.record_at(source_index.row())
        self._selected_record = record
        _fill_tree(self.record_detail, record.to_dict() if record else None)
        self._set_source_navigation(record)
        if record is None or self.controller.workspace is None:
            self._set_record_actions(())
            return
        try:
            self._set_record_actions(self.controller.available_actions(record))
        except Exception as exc:  # noqa: BLE001 - keep selection/read rendering usable
            self._set_record_actions(())
            self._set_status(f"Could not determine actions: {exc}", error=True)

    def _set_record_actions(self, actions: Sequence[ReviewAction]) -> None:
        self._record_actions = tuple(actions)
        self.record_action_combo.blockSignals(True)
        self.record_action_combo.clear()
        for action in self._record_actions:
            self.record_action_combo.addItem(action.label, action.action_id)
        self.record_action_combo.blockSignals(False)
        self._record_action_changed(self.record_action_combo.currentIndex())
        enabled = bool(self._record_actions) and self._review is not None
        self.record_action_combo.setEnabled(enabled)
        self.record_actor_input.setEnabled(enabled)
        self.record_reason_input.setEnabled(enabled)
        self.record_action_button.setEnabled(enabled)

    @Slot(int)
    def _record_action_changed(self, _index: int) -> None:
        action = self._current_record_action()
        if action is None:
            self.record_action_hint.setText(
                "No governed action is available for this record, or the selected row is historical."
            )
            return
        requirements = ["actor"]
        if action.requires_reason:
            requirements.append("reason")
        if action.requires_evidence:
            requirements.append("recorded evidence")
        if action.requires_independent_actor:
            requirements.append("a declared reviewer ID different from the record author")
        self.record_action_hint.setText(
            f"{action.label} moves the authoritative status to {action.target_status}. "
            f"Explicit {', '.join(requirements)} required; the record will be re-read after success."
        )

    def _current_record_action(self) -> ReviewAction | None:
        action_id = str(self.record_action_combo.currentData() or "")
        return next(
            (action for action in self._record_actions if action.action_id == action_id),
            None,
        )

    @Slot()
    def confirm_record_action(self) -> None:
        """Collect explicit human inputs, confirm semantically, then hand off to a worker."""
        if self._action_thread is not None or self._review_thread is not None:
            return
        record = self._selected_record
        action = self._current_record_action()
        if record is None or action is None or self._review is None:
            self._set_status("Select a current actionable record first.", error=True)
            return
        actor = self.record_actor_input.text().strip()
        reason = self.record_reason_input.text()
        if not actor:
            self._set_status(
                "An explicit actor is required before confirming an action.", error=True
            )
            self.record_actor_input.setFocus()
            return
        if action.requires_reason and not reason.strip():
            self._set_status(f"{action.label} needs a reason.", error=True)
            self.record_reason_input.setFocus()
            return
        data = record.data
        author = str(data.get("created_by") or "").strip()
        if action.requires_independent_actor and author and actor.casefold() == author.casefold():
            self._set_status(
                "This decision requires a declared reviewer ID different from the record author; "
                "the ID is not identity-verified.",
                error=True,
            )
            self.record_actor_input.setFocus()
            return
        expected_revision = data.get("revision")
        if expected_revision is not None:
            try:
                expected_revision = int(expected_revision)
            except (TypeError, ValueError):
                expected_revision = None
        request = ReviewActionRequest(
            record_type=record.record_type,
            record_id=record.record_id,
            action=action.action_id,
            actor=actor,
            reason=reason,
            note=reason,
            well_id=str(self._review.request.get("well_id") or ""),
            expected_status=record.status,
            expected_revision=expected_revision,
            expected_current=record.current,
            expected_scope=dict(record.scope),
            expected_updated_at=str(data.get("updated_at") or ""),
        )
        answer = QMessageBox.question(
            self,
            f"Confirm {action.label.lower()}",
            (
                f"{action.confirmation}?\n\n"
                f"Record: {record.record_type} / {record.record_id}\n"
                f"Current status: {record.status}\n"
                f"New status: {action.target_status}\n"
                f"Actor: {actor}\n"
                f"Reason / note: {reason.strip() or '—'}\n\n"
                "Only this confirmed action can write the authoritative record."
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._start_action_worker(request)

    def _start_action_worker(self, request: ReviewActionRequest) -> None:
        if self._closing:
            return
        thread = QThread(self)
        worker = ReviewActionWorker(self.controller, request, parent=None)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._action_succeeded)
        worker.failed.connect(self._action_failed)
        worker.succeeded.connect(thread.quit)
        worker.failed.connect(thread.quit)
        self._action_thread = thread
        self._action_worker = worker
        self._track_worker_lifecycle(
            "_action_thread", "_action_worker", thread, worker, self._action_thread_finished
        )
        self._set_busy(True)
        self._set_status(f"Executing {request.action.replace('_', ' ')} for {request.record_id}…")
        thread.start()

    @Slot(object)
    def _action_succeeded(self, result: ReviewActionResult) -> None:
        if self._closing:
            return
        # Do not patch the displayed ReviewRecord with a client-side result.  A fresh read is the
        # only success rendering, so approval metadata, history, revision and evidence remain the
        # values the domain committed.
        self.banner.clear()
        self.banner.setVisible(False)
        self._set_status(
            f"{result.action.replace('_', ' ').capitalize()} committed by {result.actor}; reloading authoritative review…"
        )
        self.request_review(verify_citations=False)

    @Slot(object)
    def _action_failed(self, error: WorkerError) -> None:
        if self._closing:
            return
        # The existing DomainReview is deliberately left in place on failure, including its
        # selection and detail tree.  The error explains stale/ineligible actions without inventing
        # a local status.
        self._set_status(f"{error.category.title()} error: {error.message}", error=True)
        self.banner.setText(error.message + (f"\n\nHint: {error.hint}" if error.hint else ""))
        self.banner.setObjectName("warningBanner")
        self.banner.setVisible(True)

    @Slot()
    def _action_thread_finished(self) -> None:
        if (
            self._complete_worker_lifecycle("_action_thread", "_action_worker")
            and not self._closing
        ):
            self._set_busy(False)

    @Slot(QModelIndex, QModelIndex)
    def _conflict_selection_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if not current.isValid() or self._review is None:
            self._selected_conflict = None
            _fill_tree(self.conflict_detail, None)
            self._set_conflict_actions(())
            return
        row = self.conflicts_model.row_payload(current.row())
        conflict = next(
            (
                item
                for item in self._review.conflicts
                if item.conflict_id == str((row or {}).get("conflict_id"))
            ),
            None,
        )
        self._selected_conflict = conflict
        _fill_tree(self.conflict_detail, conflict.to_dict() if conflict else None)
        if conflict is None or self.controller.workspace is None:
            self._set_conflict_actions(())
            return
        try:
            self._set_conflict_actions(self.controller.available_actions(conflict))
        except Exception as exc:  # noqa: BLE001 - preserve read-side selection on capability errors
            self._set_conflict_actions(())
            self._set_status(f"Could not determine conflict actions: {exc}", error=True)

    def _set_conflict_actions(self, actions: Sequence[ReviewAction]) -> None:
        self._conflict_actions = tuple(actions)
        self.conflict_candidate_combo.blockSignals(True)
        self.conflict_candidate_combo.clear()
        conflict = self._selected_conflict
        if conflict is not None:
            for candidate in conflict.candidates:
                candidate_id = str(candidate.get("item_id") or "")
                label = (
                    str(candidate.get("text") or candidate.get("original_value") or candidate_id)
                    + f"  [{candidate_id}]"
                )
                self.conflict_candidate_combo.addItem(label, candidate_id)
        self.conflict_candidate_combo.blockSignals(False)
        enabled = bool(self._conflict_actions) and conflict is not None and self._review is not None
        self.conflict_candidate_combo.setEnabled(enabled)
        self.conflict_actor_input.setEnabled(enabled)
        self.conflict_reason_input.setEnabled(enabled)
        self.conflict_action_button.setEnabled(enabled)
        self.conflict_action_hint.setText(
            "Resolve this conflict by explicitly selecting one recorded candidate; the other facts remain as history."
            if enabled
            else "Select an open conflict to choose one of its recorded candidates."
        )

    @Slot()
    def confirm_conflict_action(self) -> None:
        if self._action_thread is not None or self._review_thread is not None:
            return
        conflict = self._selected_conflict
        action = self._conflict_actions[0] if self._conflict_actions else None
        chosen_item_id = str(self.conflict_candidate_combo.currentData() or "")
        actor = self.conflict_actor_input.text().strip()
        reason = self.conflict_reason_input.text()
        if conflict is None or action is None:
            self._set_status("Select an open conflict first.", error=True)
            return
        if not chosen_item_id:
            self._set_status("Choose one of the recorded conflict candidates.", error=True)
            return
        if not actor:
            self._set_status(
                "An explicit actor is required before resolving a conflict.", error=True
            )
            self.conflict_actor_input.setFocus()
            return
        answer = QMessageBox.question(
            self,
            "Confirm conflict resolution",
            (
                f"{action.confirmation}?\n\n"
                f"Conflict: {conflict.conflict_id}\n"
                f"Candidate: {chosen_item_id}\n"
                f"Actor: {actor}\n"
                f"Reason / note: {reason.strip() or '—'}\n\n"
                "The losing facts will remain stored as retired history."
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        request = ReviewActionRequest(
            record_type="knowledge_conflict",
            record_id=conflict.conflict_id,
            action=action.action_id,
            actor=actor,
            reason=reason,
            note=reason,
            well_id=str(self._review.request.get("well_id") if self._review else ""),
            expected_status=conflict.status,
            expected_current=conflict.current,
            expected_updated_at=str(conflict.data.get("updated_at") or ""),
            chosen_item_id=chosen_item_id,
        )
        self._start_action_worker(request)

    def _clear_detail_views(self) -> None:
        self._selected_record = None
        self._selected_conflict = None
        self._set_record_actions(())
        self._set_conflict_actions(())
        self.sections_table.clearSelection()
        self.sections_table.setCurrentIndex(QModelIndex())
        _fill_tree(self.sections_detail, None)
        _fill_tree(self.record_detail, None)
        _fill_tree(self.conflict_detail, None)
        self._set_source_navigation(None)

    # -- state and shutdown -----------------------------------------------
    def _set_busy(self, busy: bool) -> None:
        self._global_busy = busy
        self.open_button.setEnabled(not busy)
        self.well_combo.setEnabled(
            not busy and self.well_combo.count() > 0 and not self._ddr_new_draft_mode
        )
        self.lifecycle_combo.setEnabled(not busy and self.well_combo.count() > 0)
        self.load_button.setEnabled(not busy and self.well_combo.count() > 0)
        self.verify_button.setEnabled(not busy and self.well_combo.count() > 0)
        self.calculation_actor_input.setEnabled(not busy and self.well_combo.count() > 0)
        self.calculation_supersedes_input.setEnabled(not busy and self.well_combo.count() > 0)
        self.calculation_confirm.setEnabled(not busy and self.well_combo.count() > 0)
        self.calculation_execute_button.setEnabled(not busy and self.well_combo.count() > 0)
        action_available = bool(self._record_actions) and self._review is not None
        self.record_action_combo.setEnabled(not busy and action_available)
        self.record_actor_input.setEnabled(not busy and action_available)
        self.record_reason_input.setEnabled(not busy and action_available)
        self.record_action_button.setEnabled(not busy and action_available)
        conflict_available = bool(self._conflict_actions) and self._selected_conflict is not None
        self.conflict_candidate_combo.setEnabled(not busy and conflict_available)
        self.conflict_actor_input.setEnabled(not busy and conflict_available)
        self.conflict_reason_input.setEnabled(not busy and conflict_available)
        self.conflict_action_button.setEnabled(not busy and conflict_available)

    def _set_status(self, message: str, *, error: bool = False) -> None:
        self.status_label.setText(message)
        from .design_system import error_text_style

        self.status_label.setStyleSheet(error_text_style() if error else "")

    def _show_exception(self, category: str, exc: Exception) -> None:
        message = str(exc) or type(exc).__name__
        hint = ""
        if hasattr(exc, "context"):
            hint = str(getattr(exc, "context", {}).get("hint") or "")
        exception_type = type(exc).__name__
        if isinstance(exc, (ValidationError, ConfigurationError, WorkspaceError)):
            visible_category = "input"
        elif isinstance(exc, KnowledgeIntegrityError) or exception_type == "IntegrityError":
            visible_category = "integrity"
        elif isinstance(exc, OSError) or exception_type in {"OperationalError", "DatabaseError"}:
            visible_category = "unavailable"
        elif isinstance(exc, DrillingIntelligenceError):
            visible_category = category
        else:
            visible_category = "unexpected"
        self._set_status(f"{visible_category.title()} error: {message}", error=True)
        self.banner.setText(message + (f"\n\nHint: {hint}" if hint else ""))
        self.banner.setObjectName("warningBanner")
        self.banner.setVisible(True)

    def _open_startup_workspace(self) -> None:
        self.open_workspace_path(self._startup_workspace, self._startup_well)

    def _load_current_review(self) -> None:
        self.request_review(verify_citations=False)

    def _verify_citations_from_button(self) -> None:
        self.request_review(verify_citations=True)

    def _track_worker_lifecycle(
        self,
        thread_name: str,
        worker_name: str,
        thread: QThread,
        worker: Any,
        finished_slot: Any,
    ) -> None:
        """Keep worker ownership until deferred QObject deletion and QThread exit."""
        destroyed = threading.Event()
        self._worker_destroyed_events[thread_name] = destroyed
        worker.destroyed.connect(
            lambda *_args: destroyed.set(),
            Qt.ConnectionType.DirectConnection,
        )
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(finished_slot)

    def _complete_worker_lifecycle(self, thread_name: str, worker_name: str) -> bool:
        """Release Python handles only after worker destruction and thread exit are proven."""
        thread = getattr(self, thread_name)
        destroyed = self._worker_destroyed_events.get(thread_name)
        if thread is None or destroyed is None:
            self._set_status(f"Worker lifecycle evidence is missing for {thread_name}.", error=True)
            return False
        if not thread.wait(self._worker_join_timeout_ms):
            self._set_status(f"QThread {thread_name} did not fully exit.", error=True)
            return False
        if not destroyed.is_set():
            self._set_status(
                f"Worker object for {thread_name} did not reach destruction.", error=True
            )
            return False
        thread.deleteLater()
        setattr(self, thread_name, None)
        setattr(self, worker_name, None)
        self._worker_destroyed_events.pop(thread_name, None)
        return True

    def owned_workers_running(self) -> bool:
        """True when a close would have to join a live worker.

        The post-``exec()`` coordinator uses this so it does not enter
        ``thread.wait()`` after quit. On the CI host that wait does not return
        while the worker is still alive, which would defeat the shutdown budget.
        """
        if any(
            thread.isRunning()
            for name in _WORKER_THREAD_ATTRS
            if (thread := getattr(self, name, None)) is not None
        ):
            return True
        return any(not event.is_set() for event in self._worker_destroyed_events.values())

    def closeEvent(self, event: QCloseEvent) -> None:
        # Stop page-owned worker threads (e.g. Batch DDR Import) before the window's
        # own workers, so no child QThread is destroyed while still running.
        for index in range(self.pages.count()):
            page = self.pages.widget(index)
            cleanup = getattr(page, "_cleanup_thread", None)
            if callable(cleanup):
                cleanup()
        threads = [
            thread
            for name in _WORKER_THREAD_ATTRS
            if (thread := getattr(self, name, None)) is not None
        ]
        for thread in threads:
            if thread.isRunning():
                thread.requestInterruption()
                thread.quit()
                # The configured join stays 10s. A shutdown budget, when set, is
                # the time still left on the one monotonic ceiling and can only
                # shorten this attempt. It is not a second, restarted timeout.
                limit = self._worker_join_timeout_ms
                budget = getattr(self, "_shutdown_join_budget_ms", None)
                if isinstance(budget, int):
                    limit = min(limit, max(0, budget))
                if not thread.wait(limit):
                    self._set_status("Waiting for a review worker to finish.", error=True)
                    event.ignore()
                    return
        for thread_name, worker_destroyed in tuple(self._worker_destroyed_events.items()):
            thread = getattr(self, thread_name)
            if thread is not None and thread.isRunning():
                self._set_status("Waiting for a worker thread to exit.", error=True)
                event.ignore()
                return
            if not worker_destroyed.is_set():
                self._set_status("Waiting for a worker object to be destroyed.", error=True)
                event.ignore()
                return
        self._closing = True
        self._pending_intake_refresh = False
        self._pending_ddr_refresh = False
        self.controller.close()
        event.accept()


__all__ = ["MainWindow"]
