"""Write-capable Qt authoring pages for Programs and Procedures.

These pages are real editors backed by the workspace database through
``EngineeringRepository`` / ``EngineeringAuthoringService`` - not read-only mocks. All
lifecycle rules (DRAFT-only mutation, freshness tokens, distinct reviewer, no inherited
approval, exact-revision linkage) are enforced by the service; the widgets only call it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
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
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..core.errors import DrillingIntelligenceError
from ..engineering.authoring import EngineeringAuthoringService
from ..engineering.export import export_record
from ..engineering.guided_source_import import (
    SUPPORTED_IMPORT_SUFFIXES,
    create_draft_from_local_file,
    decide_local_file_item,
    is_local_file_locator,
    read_local_file_excerpt,
    supported_import_formats,
)
from ..engineering.repository import EngineeringRepository
from ..engineering.templates import (
    PROCEDURE_TEMPLATES,
    PROGRAM_TEMPLATES,
    create_from_template,
    format_template_version_summary,
)
from .authoring_errors import describe_authoring_error
from .structured_evidence import EvidenceRow, evidence_from_rows
from .structured_parameters import (
    ParameterRow,
    parameters_from_rows,
    rows_from_parameters,
)


def _authoring_services(session: Any) -> tuple[Any, Any]:
    repo = EngineeringRepository(session)
    return repo, EngineeringAuthoringService(session)


_COMPLETION_STATES = (
    "MISSING",
    "DRAFT",
    "SOURCE_PROVIDED",
    "EXTRACTED_UNVERIFIED",
    "NOT_APPLICABLE",
    "OWNER_DECISION_REQUIRED",
)


def _workspace_session(workspace: Any):
    """Open a writable unit of work on the workspace database."""
    return workspace.database.unit_of_work()


class _AuthoringPageBase(QWidget):
    kind = "program"

    def __init__(self, workspace_getter: Callable[[], Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._workspace_getter = workspace_getter
        self._program_id: str | None = None
        self._record: Any = None
        self._build_ui()

    # -- helpers -----------------------------------------------------------
    def _workspace(self) -> Any:
        workspace = self._workspace_getter()
        if workspace is None:
            raise DrillingIntelligenceError("no workspace is open")
        return workspace

    def _services(self, session: Any) -> tuple[EngineeringRepository, EngineeringAuthoringService]:
        return EngineeringRepository(session), EngineeringAuthoringService(session)

    def _token(self, session: Any, row: Any) -> str:
        return EngineeringAuthoringService._token(row)

    def _notify(self, message: str) -> None:
        self.status_label.setText(message)

    def _error(self, exc: Exception) -> None:
        # Non-modal by design: a blocking dialog would hang headless/offscreen runs.
        # Structured refusals (checklists, stale tokens) are rendered readably.
        self.status_label.setText(describe_authoring_error(exc))

    def _refresh_records(self) -> None:
        try:
            workspace = self._workspace()
        except DrillingIntelligenceError:
            self.record_list.clear()
            return
        with _workspace_session(workspace) as session:
            repo, _service = self._services(session)
            rows = repo.list_programs() if self.kind == "program" else repo.list_procedures()
        self.record_list.clear()
        for row in rows:
            item = QListWidgetItem(
                f"{row.code or '-'} | {row.title} | rev {row.revision} | {row.status}"
                + (" | current" if row.is_current else "")
            )
            item.setData(Qt.ItemDataRole.UserRole, row.id)
            self.record_list.addItem(item)

    def _open_selected(self) -> None:
        item = self.record_list.currentItem()
        if item is None:
            self._notify("Select a record first.")
            return
        self._program_id = item.data(Qt.ItemDataRole.UserRole)
        with _workspace_session(self._workspace()) as session:
            repo, _service = self._services(session)
            self._record = (
                repo.get_program(self._program_id)
                if self.kind == "program"
                else repo.get_procedure(self._program_id)
            )
        self._load_record_into_editor()

    # -- lifecycle actions (shared by Program and Procedure pages) ----------
    def _actor(self) -> str:
        return self.author_input.text().strip() or "ui-actor"

    def _lifecycle_call(self, fn, *args, **kwargs) -> bool:
        """Run one lifecycle transition; return True only if it actually succeeded."""
        if self._program_id is None:
            self._notify("Open a record first.")
            return False
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                row = (
                    repo.get_program(self._program_id)
                    if self.kind == "program"
                    else repo.get_procedure(self._program_id)
                )
                fn(service, repo, row, session, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            self._error(exc)
            return False
        self._refresh_records()
        self._load_record_into_editor()
        return True

    def _do_review(self) -> None:
        note = self.note_input.text().strip() or "reviewed via UI"

        def call(service, repo, row, session):
            service.record_review(
                self.kind,
                row.id,
                expected_updated_at=self._token(session, row),
                by=self._actor(),
                note=note,
            )

        if self._lifecycle_call(call):
            self._notify(
                "Review recorded (declared attribution; structural review is not approval)."
            )

    def _do_decide(self, approved: bool) -> None:
        reason = self.note_input.text().strip() or ("approve" if approved else "reject")

        def call(service, repo, row, session):
            service.decide(
                self.kind,
                row.id,
                expected_updated_at=self._token(session, row),
                by=self._actor(),
                approved=approved,
                reason=reason,
            )

        if self._lifecycle_call(call):
            self._notify(
                f"Decision recorded: {'APPROVED' if approved else 'REJECTED'} (exact revision)."
            )

    def _do_revise(self) -> None:
        def call(service, repo, row, session):
            new_row = (
                repo.revise_program(row.id, by=self._actor())
                if self.kind == "program"
                else repo.revise_procedure(row.id, by=self._actor())
            )
            self._program_id = new_row.id  # open the new DRAFT revision in the editor

        if self._lifecycle_call(call):
            self._notify("New DRAFT revision created; approval is not inherited.")

    def _do_compare_previous(self) -> None:
        if self._program_id is None:
            self._notify("Open a record first.")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                row = (
                    repo.get_program(self._program_id)
                    if self.kind == "program"
                    else repo.get_procedure(self._program_id)
                )
                old_id = row.supersedes_id
                if not old_id:
                    self._notify("This revision has no predecessor to compare with.")
                    return
                result = (
                    service.compare_programs(old_id, row.id)
                    if self.kind == "program"
                    else service.compare_procedures(old_id, row.id)
                )
            changed = result.get("changed", result)
            self._notify(f"Comparison vs rev predecessor: {str(changed)[:200]}")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    # -- subclass hooks ----------------------------------------------------
    def _build_ui(self) -> None:
        raise NotImplementedError

    def _load_record_into_editor(self) -> None:
        raise NotImplementedError


class ProgramBuilderPage(_AuthoringPageBase):
    """Program library + structured section editor backed by the authoring service."""

    kind = "program"

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        header = QHBoxLayout()
        header.addWidget(
            QLabel(
                "<b>Program Builder</b> — create, edit, validate, submit and "
                "export exact Program revisions"
            )
        )
        root.addLayout(header)

        create_box = QGroupBox("Create DRAFT Program")
        form = QFormLayout(create_box)
        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("Program title (required)")
        self.code_input = QLineEdit()
        self.code_input.setPlaceholderText("Controlled code, e.g. W-17-DRP")
        self.author_input = QLineEdit()
        self.author_input.setPlaceholderText("Declared author attribution (not authentication)")
        self.well_input = QLineEdit()
        self.well_input.setPlaceholderText("Registered well ID (optional scope)")
        self.template_combo = QComboBox()
        self.template_combo.addItem("(blank)", None)
        for name in sorted(PROGRAM_TEMPLATES):
            self.template_combo.addItem(name, name)
        form.addRow("Title", self.title_input)
        form.addRow("Code", self.code_input)
        form.addRow("Author", self.author_input)
        form.addRow("Well ID", self.well_input)
        form.addRow("Template", self.template_combo)
        create_row = QHBoxLayout()
        self.create_button = QPushButton("Create DRAFT")
        self.create_button.clicked.connect(self._create)
        create_row.addWidget(self.create_button)
        self.refresh_button = QPushButton("Refresh list")
        self.refresh_button.clicked.connect(self._refresh_records)
        create_row.addWidget(self.refresh_button)
        form.addRow(create_row)
        root.addWidget(create_box)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.record_list = QListWidget()
        self.record_list.currentItemChanged.connect(lambda *_: self._open_selected())
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("Programs (exact revisions)"))
        left_layout.addWidget(self.record_list)
        self.open_button = QPushButton("Open selected revision")
        self.open_button.clicked.connect(self._open_selected)
        left_layout.addWidget(self.open_button)
        splitter.addWidget(left)

        middle = QTabWidget()
        sections_tab = QWidget()
        mid_layout = QVBoxLayout(sections_tab)
        mid_layout.addWidget(QLabel("Sections (table of contents)"))
        self.section_list = QListWidget()
        self.section_list.currentItemChanged.connect(lambda *_: self._load_section())
        mid_layout.addWidget(self.section_list)
        section_buttons = QHBoxLayout()
        self.section_add_button = QPushButton("Add section")
        self.section_add_button.clicked.connect(self._add_section)
        self.section_up_button = QPushButton("Move up")
        self.section_up_button.clicked.connect(lambda: self._move_section(-1))
        self.section_down_button = QPushButton("Move down")
        self.section_down_button.clicked.connect(lambda: self._move_section(1))
        for button in (self.section_add_button, self.section_up_button, self.section_down_button):
            section_buttons.addWidget(button)
        mid_layout.addLayout(section_buttons)
        middle.addTab(sections_tab, "Sections")

        targets_tab = QWidget()
        targets_layout = QVBoxLayout(targets_tab)
        targets_layout.addWidget(QLabel("Planned targets (explicit values and units)"))
        self.target_list = QListWidget()
        self.target_list.currentItemChanged.connect(lambda *_: self._load_target())
        targets_layout.addWidget(self.target_list)
        target_buttons = QHBoxLayout()
        self.target_add_button = QPushButton("Add target")
        self.target_add_button.clicked.connect(self._add_target)
        self.target_up_button = QPushButton("Move up")
        self.target_up_button.clicked.connect(lambda: self._move_target(-1))
        self.target_down_button = QPushButton("Move down")
        self.target_down_button.clicked.connect(lambda: self._move_target(1))
        for button in (self.target_add_button, self.target_up_button, self.target_down_button):
            target_buttons.addWidget(button)
        targets_layout.addLayout(target_buttons)
        middle.addTab(targets_tab, "Targets")
        splitter.addWidget(middle)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        editor_box = QGroupBox("Section editor")
        editor_form = QFormLayout(editor_box)
        self.section_title_input = QLineEdit()
        self.section_key_input = QLineEdit()
        self.section_state_combo = QComboBox()
        self.section_state_combo.addItems(_COMPLETION_STATES)
        self.section_source_input = QLineEdit()
        self.section_content_input = QTextEdit()
        editor_form.addRow("Title", self.section_title_input)
        editor_form.addRow("Section key", self.section_key_input)
        editor_form.addRow("Completion state", self.section_state_combo)
        editor_form.addRow("Source reference", self.section_source_input)
        editor_form.addRow("Content", self.section_content_input)
        self.section_save_button = QPushButton("Save section")
        self.section_save_button.clicked.connect(self._save_section)
        editor_form.addRow(self.section_save_button)
        right_layout.addWidget(editor_box)

        target_box = QGroupBox("Target editor")
        target_form = QFormLayout(target_box)
        self.target_name_input = QLineEdit()
        self.target_hole_input = QLineEdit()
        self.target_hole_input.setPlaceholderText("in")
        self.target_casing_input = QLineEdit()
        self.target_formation_input = QLineEdit()
        self.target_depth_value_input = QLineEdit()
        self.target_depth_unit_input = QLineEdit()
        self.target_depth_unit_input.setPlaceholderText("explicit unit, e.g. m")
        self.target_duration_input = QLineEdit()
        self.target_duration_input.setPlaceholderText("days")
        self.target_mud_value_input = QLineEdit()
        self.target_mud_unit_input = QLineEdit()
        self.target_mud_unit_input.setPlaceholderText("explicit unit, e.g. ppg")
        self.target_npt_input = QLineEdit()
        self.target_npt_input.setPlaceholderText("hours")
        self.target_cost_value_input = QLineEdit()
        self.target_cost_unit_input = QLineEdit()
        self.target_cost_unit_input.setPlaceholderText("currency/unit, e.g. USD")
        self.target_source_input = QLineEdit()
        self.target_section_key_input = QLineEdit()
        self.target_section_key_input.setPlaceholderText(
            "Exact canonical key, e.g. e_mud (blank means not associated)"
        )
        target_form.addRow("Target name", self.target_name_input)
        target_form.addRow("Hole size (in)", self.target_hole_input)
        target_form.addRow("Casing program", self.target_casing_input)
        target_form.addRow("Formation top", self.target_formation_input)
        target_form.addRow("Planned depth value", self.target_depth_value_input)
        target_form.addRow("Depth unit", self.target_depth_unit_input)
        target_form.addRow("Duration (days)", self.target_duration_input)
        target_form.addRow("Mud weight value", self.target_mud_value_input)
        target_form.addRow("MW unit", self.target_mud_unit_input)
        target_form.addRow("NPT allowance (h)", self.target_npt_input)
        target_form.addRow("Cost value", self.target_cost_value_input)
        target_form.addRow("Cost currency/unit", self.target_cost_unit_input)
        target_form.addRow("Source reference", self.target_source_input)
        target_form.addRow("Exact Program section key (optional)", self.target_section_key_input)
        self.target_save_button = QPushButton("Save target")
        self.target_save_button.clicked.connect(self._save_target)
        target_form.addRow(self.target_save_button)
        right_layout.addWidget(target_box)

        completeness_box = QGroupBox("Completeness panel (structural only - not an approval)")
        completeness_layout = QVBoxLayout(completeness_box)
        self.completeness_list = QListWidget()
        completeness_layout.addWidget(self.completeness_list)
        self.completeness_summary = QLabel("No Program selected.")
        self.completeness_summary.setWordWrap(True)
        completeness_layout.addWidget(self.completeness_summary)
        right_layout.addWidget(completeness_box)
        splitter.addWidget(right)
        root.addWidget(splitter, 1)

        actions = QHBoxLayout()
        self.validate_button = QPushButton("Validate (structural only)")
        self.validate_button.clicked.connect(self._validate)
        self.submit_button = QPushButton("Submit for review")
        self.submit_button.clicked.connect(self._submit)
        self.review_button = QPushButton("Review")
        self.review_button.clicked.connect(self._do_review)
        self.approve_button = QPushButton("Approve")
        self.approve_button.clicked.connect(lambda: self._do_decide(True))
        self.reject_button = QPushButton("Reject")
        self.reject_button.clicked.connect(lambda: self._do_decide(False))
        self.revise_button = QPushButton("Revise (new DRAFT)")
        self.revise_button.clicked.connect(self._do_revise)
        self.compare_button = QPushButton("Compare vs predecessor")
        self.compare_button.clicked.connect(self._do_compare_previous)
        self.export_button = QPushButton("Export…")
        self.export_button.clicked.connect(self._export)
        for button in (
            self.validate_button,
            self.submit_button,
            self.review_button,
            self.approve_button,
            self.reject_button,
            self.revise_button,
            self.compare_button,
            self.export_button,
        ):
            actions.addWidget(button)
        self.redact_combo = QComboBox()
        self.redact_combo.addItems(["full fidelity", "redact source paths (path-redaction-v1)"])
        actions.addWidget(self.redact_combo)
        actions.addWidget(QLabel("Note/reason"))
        self.note_input = QLineEdit()
        self.note_input.setPlaceholderText("reasoned note (required by review/decision)")
        actions.addWidget(self.note_input)
        root.addLayout(actions)
        self.status_label = QLabel("No Program selected.")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        self._refresh_records()

    # -- actions -----------------------------------------------------------
    def _create(self) -> None:
        title = self.title_input.text().strip()
        author = self.author_input.text().strip()
        if not title or not author:
            self._notify("Title and author attribution are required.")
            return
        template = self.template_combo.currentData()
        try:
            with _workspace_session(self._workspace()) as session:
                repo, _service = self._services(session)
                if template:
                    record = create_from_template(
                        _service,
                        "program",
                        template,
                        content={
                            "title": title,
                            "code": self.code_input.text().strip() or None,
                            "author": author,
                            "well_id": self.well_input.text().strip() or None,
                        },
                    )
                else:
                    record = repo.create_program(
                        title=title,
                        code=self.code_input.text().strip(),
                        author=author,
                        created_by=author,
                        well_id=self.well_input.text().strip() or None,
                    )
                self._program_id = record.id
                self._record = repo.get_program(record.id)
            self._refresh_records()
            self._load_record_into_editor()
            self._notify(f"Created DRAFT Program rev {self._record.revision}.")
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            self._error(exc)

    def _load_record_into_editor(self) -> None:
        if self._program_id is None:
            return
        with _workspace_session(self._workspace()) as session:
            repo, _service = self._services(session)
            self._record = repo.get_program(self._program_id)
            sections = repo.list_program_sections(self._program_id)
        self.section_list.clear()
        for s in sections:
            item = QListWidgetItem(f"{s.sequence}. {s.title} [{s.completion_state}]")
            item.setData(Qt.ItemDataRole.UserRole, s.id)
            self.section_list.addItem(item)
        targets = repo.list_targets(self._program_id)
        self.target_list.clear()
        for t in targets:
            item = QListWidgetItem(
                f"{t.sequence}. {t.name or '-'} — depth "
                f"{t.planned_depth_md_value if t.planned_depth_md_value is not None else '-'} "
                f"{t.planned_depth_md_unit or ''}"
            )
            item.setData(Qt.ItemDataRole.UserRole, t.id)
            self.target_list.addItem(item)
        self._notify(
            f"{self._record.code or '-'} rev {self._record.revision} — {self._record.status}"
            + (" (current)" if self._record.is_current else " (historical)")
        )
        self._refresh_completeness()

    def _refresh_completeness(self, validation: dict[str, Any] | None = None) -> None:
        """Render the per-section completeness panel from stored states.

        Structural completeness only: a fully "complete" panel is not engineering
        adequacy and never implies approval.
        """
        if self._program_id is None:
            self.completeness_list.clear()
            self.completeness_summary.setText("No Program selected.")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                sections = repo.list_program_sections(self._program_id)
                if validation is None:
                    validation = service.validate_program(self._program_id)
        except Exception:  # noqa: BLE001 - panel degrades to a notice, never crashes the page
            self.completeness_summary.setText("Completeness unavailable.")
            return
        self.completeness_list.clear()
        states: dict[str, int] = {}
        for sec in sections:
            state = str(sec.completion_state)
            states[state] = states.get(state, 0) + 1
            self.completeness_list.addItem(f"{sec.sequence}. {sec.title} — {state}")
        if not sections:
            self.completeness_list.addItem("(no sections yet)")
        targets = validation.get("missing", [])
        unresolved = validation.get("unresolved_sections", [])
        ready = validation.get("ready_for_review")
        parts = [f"{k}: {v}" for k, v in sorted(states.items())]
        self.completeness_summary.setText(
            f"Sections {len(sections)} ({', '.join(parts) if parts else 'none'}) · "
            f"missing={targets or '[]'} · unresolved={unresolved or '[]'} · "
            f"ready_for_review={ready}. Structural only - approval is not implied."
        )

    # -- target editor -----------------------------------------------------
    @staticmethod
    def _num(text: str) -> float | None:
        text = text.strip()
        if not text:
            return None
        value = float(text)  # ValueError surfaces as a validation error below
        return value

    def _selected_target_id(self) -> str | None:
        item = self.target_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _load_target(self) -> None:
        target_id = self._selected_target_id()
        if target_id is None or self._program_id is None:
            return
        with _workspace_session(self._workspace()) as session:
            repo, _service = self._services(session)
            targets = {t.id: t for t in repo.list_targets(self._program_id)}
        t = targets.get(target_id)
        if t is None:
            return
        self.target_name_input.setText(t.name or "")
        self._target_attributes = dict(t.attributes or {})
        self.target_section_key_input.setText(
            str(self._target_attributes.get("program_section_key") or "")
        )
        self.target_hole_input.setText("" if t.hole_size_in is None else str(t.hole_size_in))
        self.target_casing_input.setText(t.casing_program or "")
        self.target_formation_input.setText(t.formation_top or "")
        self.target_depth_value_input.setText(
            "" if t.planned_depth_md_value is None else str(t.planned_depth_md_value)
        )
        self.target_depth_unit_input.setText(t.planned_depth_md_unit or "")
        self.target_duration_input.setText(
            "" if t.planned_duration_days is None else str(t.planned_duration_days)
        )
        self.target_mud_value_input.setText(
            "" if t.planned_mud_weight_value is None else str(t.planned_mud_weight_value)
        )
        self.target_mud_unit_input.setText(t.planned_mud_weight_unit or "")
        self.target_npt_input.setText(
            "" if t.planned_npt_hours is None else str(t.planned_npt_hours)
        )
        self.target_cost_value_input.setText(
            "" if t.planned_cost_value is None else str(t.planned_cost_value)
        )
        self.target_cost_unit_input.setText(t.planned_cost_unit or "")
        source = ""
        for entry in t.provenance or []:
            if isinstance(entry, dict) and entry.get("source_reference"):
                source = str(entry["source_reference"])
                break
        self.target_source_input.setText(source)

    def _target_fields(self) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "name": self.target_name_input.text().strip(),
            "hole_size_in": self._num(self.target_hole_input.text()),
            "casing_program": self.target_casing_input.text().strip() or None,
            "formation_top": self.target_formation_input.text().strip() or None,
            "planned_depth_md_value": self._num(self.target_depth_value_input.text()),
            "planned_depth_md_unit": self.target_depth_unit_input.text().strip(),
            "planned_duration_days": self._num(self.target_duration_input.text()),
            "planned_mud_weight_value": self._num(self.target_mud_value_input.text()),
            "planned_mud_weight_unit": self.target_mud_unit_input.text().strip(),
            "planned_npt_hours": self._num(self.target_npt_input.text()),
            "planned_cost_value": self._num(self.target_cost_value_input.text()),
            "planned_cost_unit": self.target_cost_unit_input.text().strip(),
        }
        source = self.target_source_input.text().strip()
        fields["provenance"] = [{"source_reference": source}] if source else []
        attributes = dict(getattr(self, "_target_attributes", {}))
        section_key = self.target_section_key_input.text().strip()
        if section_key:
            attributes["program_section_key"] = section_key
        else:
            attributes.pop("program_section_key", None)
        fields["attributes"] = attributes
        return fields

    def _add_target(self) -> None:
        if self._program_id is None:
            self._notify("Open or create a Program first.")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                program = repo.get_program(self._program_id)
                service.add_program_target(
                    program.id,
                    expected_updated_at=self._token(session, program),
                    name=f"Target {self.target_list.count() + 1}",
                )
            self._load_record_into_editor()
            self._notify("Target added (DRAFT).")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _save_target(self) -> None:
        target_id = self._selected_target_id()
        if target_id is None or self._program_id is None:
            self._notify("Select a target to save.")
            return
        try:
            fields = self._target_fields()
        except ValueError:
            self._notify("Error: numeric fields must be finite numbers (no NaN/Infinity/bool).")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                program = repo.get_program(self._program_id)
                service.update_program_target(
                    program.id,
                    target_id,
                    expected_updated_at=self._token(session, program),
                    changes=fields,
                )
            self._load_record_into_editor()
            self._notify("Target saved.")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _move_target(self, delta: int) -> None:
        target_id = self._selected_target_id()
        if target_id is None or self._program_id is None:
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                program = repo.get_program(self._program_id)
                targets = repo.list_targets(self._program_id)
                ordered = [t.id for t in targets]
                index = ordered.index(target_id)
                new_index = max(0, min(len(ordered) - 1, index + delta))
                if new_index != index:
                    ordered.insert(new_index, ordered.pop(index))
                    service.reorder_program_targets(
                        program.id,
                        expected_updated_at=self._token(session, program),
                        ordered_ids=ordered,
                    )
            self._load_record_into_editor()
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _selected_section_id(self) -> str | None:
        item = self.section_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _load_section(self) -> None:
        section_id = self._selected_section_id()
        if section_id is None or self._program_id is None:
            return
        with _workspace_session(self._workspace()) as session:
            repo, _service = self._services(session)
            sections = {s.id: s for s in repo.list_program_sections(self._program_id)}
        s = sections.get(section_id)
        if s is None:
            return
        self.section_title_input.setText(s.title)
        self.section_key_input.setText(s.section_key)
        index = self.section_state_combo.findText(s.completion_state)
        self.section_state_combo.setCurrentIndex(index if index >= 0 else 0)
        self.section_source_input.setText(s.source_reference or "")
        self.section_content_input.setPlainText(s.content)

    def _add_section(self) -> None:
        if self._program_id is None:
            self._notify("Open or create a Program first.")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                program = repo.get_program(self._program_id)
                service.add_program_section(
                    program.id,
                    expected_updated_at=self._token(session, program),
                    section_key=f"section_{self.section_list.count() + 1}",
                    title=f"New section {self.section_list.count() + 1}",
                    content="",
                )
            self._load_record_into_editor()
            self._notify("Section added (DRAFT).")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _save_section(self) -> None:
        section_id = self._selected_section_id()
        if section_id is None or self._program_id is None:
            self._notify("Select a section to save.")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                program = repo.get_program(self._program_id)
                service.update_program_section(
                    program.id,
                    section_id,
                    expected_updated_at=self._token(session, program),
                    changes={
                        "title": self.section_title_input.text(),
                        "section_key": self.section_key_input.text(),
                        "completion_state": self.section_state_combo.currentText(),
                        "source_reference": self.section_source_input.text() or None,
                        "content": self.section_content_input.toPlainText(),
                    },
                )
            self._load_record_into_editor()
            self._notify("Section saved.")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _move_section(self, delta: int) -> None:
        section_id = self._selected_section_id()
        if section_id is None or self._program_id is None:
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                program = repo.get_program(self._program_id)
                sections = repo.list_program_sections(self._program_id)
                ordered = [s.id for s in sections]
                index = ordered.index(section_id)
                new_index = max(0, min(len(ordered) - 1, index + delta))
                if new_index != index:
                    ordered.insert(new_index, ordered.pop(index))
                    service.reorder_program_sections(
                        program.id,
                        expected_updated_at=self._token(session, program),
                        ordered_ids=ordered,
                    )
            self._load_record_into_editor()
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _validate(self) -> None:
        if self._program_id is None:
            self._notify("Open a Program first.")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                _repo, service = self._services(session)
                result = service.validate_program(self._program_id)
            ready = result.get("ready_for_review")
            missing = result.get("missing", [])
            self._refresh_completeness(result)
            self._notify(
                f"Structural validation: ready_for_review={ready}; missing={missing}. "
                "This is not a technical approval."
            )
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _submit(self) -> None:
        if self._program_id is None:
            self._notify("Open a Program first.")
            return
        author = self.author_input.text().strip() or "ui-author"
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                program = repo.get_program(self._program_id)
                service.submit(
                    "program",
                    program.id,
                    expected_updated_at=self._token(session, program),
                    by=author,
                )
            self._load_record_into_editor()
            self._notify("Submitted for review (submission is not approval).")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _export(self) -> None:
        if self._program_id is None:
            self._notify("Open a Program first.")
            return
        path, _selected = QFileDialog.getSaveFileName(
            self,
            "Export Program",
            "program.docx",
            "Documents (*.docx);;JSON (*.json);;HTML (*.html);;PDF (*.pdf)",
        )
        if not path:
            return
        fmt = path.rsplit(".", 1)[-1].lower()
        if fmt not in ("json", "html", "docx", "pdf"):
            fmt = "docx"
        try:
            with _workspace_session(self._workspace()) as session:
                _repo, service = self._services(session)
                result = export_record(
                    service,
                    "program",
                    self._program_id,
                    fmt=fmt,
                    out_path=path,
                    redact=self.redact_combo.currentIndex() == 1,
                )
            self._notify(f"Exported to {result['path']} ({result['format']}).")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)


class ProcedureBuilderPage(_AuthoringPageBase):
    """Procedure library + ordered step editor backed by the authoring service."""

    kind = "procedure"

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.addWidget(
            QLabel(
                "<b>Procedure Builder</b> — create, edit, validate, link to an "
                "exact Program revision, and export Procedures"
            )
        )

        create_box = QGroupBox("Create DRAFT Procedure")
        form = QFormLayout(create_box)
        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("Procedure title (required)")
        self.purpose_input = QTextEdit()
        self.purpose_input.setPlaceholderText(
            "Purpose & scope (required before review submission; editable on a DRAFT revision)"
        )
        self.purpose_input.setMaximumHeight(64)
        self.code_input = QLineEdit()
        self.code_input.setPlaceholderText("Controlled code")
        self.author_input = QLineEdit()
        self.author_input.setPlaceholderText("Declared author attribution (not authentication)")
        self.well_input = QLineEdit()
        self.well_input.setPlaceholderText("Registered well ID (optional scope)")
        self.template_combo = QComboBox()
        self.template_combo.addItem("(blank)", None)
        for name in sorted(PROCEDURE_TEMPLATES):
            self.template_combo.addItem(name, name)
        form.addRow("Title", self.title_input)
        form.addRow("Purpose & scope", self.purpose_input)
        form.addRow("Code", self.code_input)
        form.addRow("Author", self.author_input)
        form.addRow("Well ID", self.well_input)
        form.addRow("Template", self.template_combo)
        create_row = QHBoxLayout()
        self.create_button = QPushButton("Create DRAFT")
        self.create_button.clicked.connect(self._create)
        self.save_purpose_button = QPushButton("Save purpose & scope")
        self.save_purpose_button.clicked.connect(self._save_purpose)
        self.generate_button = QPushButton("Generate from Program revision…")
        self.generate_button.clicked.connect(self._generate_from_program)
        self.refresh_button = QPushButton("Refresh list")
        self.refresh_button.clicked.connect(self._refresh_records)
        create_row.addWidget(self.create_button)
        create_row.addWidget(self.save_purpose_button)
        create_row.addWidget(self.generate_button)
        create_row.addWidget(self.refresh_button)
        form.addRow(create_row)
        root.addWidget(create_box)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.record_list = QListWidget()
        self.record_list.currentItemChanged.connect(lambda *_: self._open_selected())
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("Procedures (exact revisions)"))
        left_layout.addWidget(self.record_list)
        self.open_button = QPushButton("Open selected revision")
        self.open_button.clicked.connect(self._open_selected)
        left_layout.addWidget(self.open_button)
        splitter.addWidget(left)

        middle = QWidget()
        mid_layout = QVBoxLayout(middle)
        mid_layout.addWidget(QLabel("Steps (ordered)"))
        self.step_list = QListWidget()
        self.step_list.currentItemChanged.connect(self._execution_step_changed)
        mid_layout.addWidget(self.step_list)
        step_buttons = QHBoxLayout()
        self.step_add_button = QPushButton("Add step")
        self.step_add_button.clicked.connect(self._add_step)
        self.step_up_button = QPushButton("Move up")
        self.step_up_button.clicked.connect(lambda: self._move_step(-1))
        self.step_down_button = QPushButton("Move down")
        self.step_down_button.clicked.connect(lambda: self._move_step(1))
        for button in (self.step_add_button, self.step_up_button, self.step_down_button):
            step_buttons.addWidget(button)
        mid_layout.addLayout(step_buttons)
        splitter.addWidget(middle)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        editor_box = QGroupBox("Step editor")
        editor_form = QFormLayout(editor_box)
        self.step_title_input = QLineEdit()
        self.step_instructions_input = QTextEdit()
        self.step_role_input = QLineEdit()
        self.step_equipment_input = QTextEdit()
        self.step_preconditions_input = QTextEdit()
        self.step_parameters_table = QTableWidget(0, 4)
        self.step_parameters_table.setHorizontalHeaderLabels(
            ["Name", "Value", "Unit", "Source reference"]
        )
        self.step_parameters_table.horizontalHeader().setStretchLastSection(True)
        self.step_parameters_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.step_parameters_table.setToolTip(
            "One row per parameter. Numbers are stored as numbers; unit is required."
        )
        parameter_box = QWidget()
        parameter_layout = QVBoxLayout(parameter_box)
        parameter_layout.setContentsMargins(0, 0, 0, 0)
        parameter_layout.addWidget(self.step_parameters_table)
        parameter_buttons = QHBoxLayout()
        self.step_parameter_add_button = QPushButton("Add parameter")
        self.step_parameter_add_button.clicked.connect(self._on_add_parameter_clicked)
        self.step_parameter_remove_button = QPushButton("Remove selected")
        self.step_parameter_remove_button.clicked.connect(self._on_remove_parameter_clicked)
        parameter_buttons.addWidget(self.step_parameter_add_button)
        parameter_buttons.addWidget(self.step_parameter_remove_button)
        parameter_layout.addLayout(parameter_buttons)
        self.step_expected_input = QTextEdit()
        self.step_acceptance_input = QTextEdit()
        self.step_evidence_input = QTextEdit()
        self.step_safety_input = QTextEdit()
        self.step_contingency_input = QTextEdit()
        self.step_hold_check = QComboBox()
        self.step_hold_check.addItems(["no", "yes (HOLD POINT)"])
        self.step_state_combo = QComboBox()
        self.step_state_combo.addItems(_COMPLETION_STATES)
        self.step_source_input = QLineEdit()
        editor_form.addRow("Title", self.step_title_input)
        editor_form.addRow("Instructions", self.step_instructions_input)
        editor_form.addRow("Responsible role", self.step_role_input)
        editor_form.addRow("Equipment", self.step_equipment_input)
        editor_form.addRow("Preconditions", self.step_preconditions_input)
        editor_form.addRow("Parameters", parameter_box)
        editor_form.addRow("Expected result", self.step_expected_input)
        editor_form.addRow("Acceptance criteria", self.step_acceptance_input)
        editor_form.addRow("Evidence required", self.step_evidence_input)
        editor_form.addRow("Safety controls", self.step_safety_input)
        editor_form.addRow("Contingency", self.step_contingency_input)
        editor_form.addRow("Hold point", self.step_hold_check)
        editor_form.addRow("Completion state", self.step_state_combo)
        editor_form.addRow("Source reference", self.step_source_input)
        self.step_save_button = QPushButton("Save step")
        self.step_save_button.clicked.connect(self._save_step)
        editor_form.addRow(self.step_save_button)
        right_layout.addWidget(editor_box)
        splitter.addWidget(right)
        root.addWidget(splitter, 1)

        link_box = QGroupBox("Exact Program revision link")
        link_layout = QHBoxLayout(link_box)
        self.program_combo = QComboBox()
        self.refresh_programs_button = QPushButton("Reload Programs")
        self.refresh_programs_button.clicked.connect(self._reload_programs)
        self.link_button = QPushButton("Link to selected Program revision")
        self.link_button.clicked.connect(self._link_program)
        self.link_status_label = QLabel("NONE")
        link_layout.addWidget(QLabel("Program:"))
        link_layout.addWidget(self.program_combo)
        link_layout.addWidget(self.refresh_programs_button)
        link_layout.addWidget(self.link_button)
        link_layout.addWidget(self.link_status_label)
        root.addWidget(link_box)
        mapping_box = QGroupBox("Program-to-Procedure source mapping (not approval)")
        mapping_layout = QVBoxLayout(mapping_box)
        self.source_mapping_text = QTextEdit()
        self.source_mapping_text.setReadOnly(True)
        self.source_mapping_text.setMaximumHeight(125)
        self.source_mapping_text.setPlainText(
            "Open a generated Procedure revision to inspect its section dispositions and exact source links."
        )
        mapping_layout.addWidget(self.source_mapping_text)
        root.addWidget(mapping_box)
        self.link_impact_label = QLabel("Link impact: NONE — no exact Program revision is linked.")
        root.addWidget(self.link_impact_label)

        exec_box = QGroupBox("Execution record mode (append-only; never edits the step)")
        exec_form = QFormLayout(exec_box)
        self.exec_performer_input = QLineEdit()
        self.exec_performer_input.setPlaceholderText("declared performer attribution (required)")
        self.exec_outcome_combo = QComboBox()
        self.exec_outcome_combo.addItems(["EXECUTED", "NOT_EXECUTED", "DEVIATED"])
        self.exec_note_input = QLineEdit()
        self.exec_note_input.setPlaceholderText("optional note")
        self.exec_evidence_table = QTableWidget(0, 4)
        self.exec_evidence_table.setHorizontalHeaderLabels(
            ["Source reference", "Document ID", "Version ID", "Locator (key=value; ...)"]
        )
        self.exec_evidence_table.horizontalHeader().setStretchLastSection(True)
        self.exec_evidence_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.exec_evidence_table.setMaximumHeight(120)
        evidence_box = QWidget()
        evidence_layout = QVBoxLayout(evidence_box)
        evidence_layout.setContentsMargins(0, 0, 0, 0)
        evidence_layout.addWidget(self.exec_evidence_table)
        evidence_buttons = QHBoxLayout()
        self.exec_evidence_add_button = QPushButton("Add reference")
        self.exec_evidence_add_button.clicked.connect(self._on_add_evidence_clicked)
        self.exec_evidence_remove_button = QPushButton("Remove selected")
        self.exec_evidence_remove_button.clicked.connect(self._on_remove_evidence_clicked)
        evidence_buttons.addWidget(self.exec_evidence_add_button)
        evidence_buttons.addWidget(self.exec_evidence_remove_button)
        evidence_layout.addLayout(evidence_buttons)
        self.exec_record_button = QPushButton("Record execution on selected step")
        self.exec_policy_label = QLabel(
            "Execution is blocked until an approved, current Procedure and exact current Program link are selected."
        )
        self.exec_policy_label.setWordWrap(True)
        self.exec_record_button.clicked.connect(self._record_execution)
        self.exec_list = QListWidget()
        exec_form.addRow("Performed by", self.exec_performer_input)
        exec_form.addRow("Outcome", self.exec_outcome_combo)
        exec_form.addRow("Note", self.exec_note_input)
        exec_form.addRow("Evidence references", evidence_box)
        exec_form.addRow(self.exec_policy_label)
        exec_form.addRow(
            QLabel(
                "Recording requires a current APPROVED Procedure; declared actor text is not authentication."
            )
        )
        exec_form.addRow(self.exec_record_button)
        exec_form.addRow(QLabel("Recorded executions (append-only):"))
        exec_form.addRow(self.exec_list)
        root.addWidget(exec_box)

        actions = QHBoxLayout()
        self.validate_button = QPushButton("Validate (structural only)")
        self.validate_button.clicked.connect(self._validate)
        self.submit_button = QPushButton("Submit for review")
        self.submit_button.clicked.connect(self._submit)
        self.review_button = QPushButton("Review")
        self.review_button.clicked.connect(self._do_review)
        self.approve_button = QPushButton("Approve")
        self.approve_button.clicked.connect(lambda: self._do_decide(True))
        self.reject_button = QPushButton("Reject")
        self.reject_button.clicked.connect(lambda: self._do_decide(False))
        self.revise_button = QPushButton("Revise (new DRAFT)")
        self.revise_button.clicked.connect(self._do_revise)
        self.compare_button = QPushButton("Compare vs predecessor")
        self.compare_button.clicked.connect(self._do_compare_previous)
        self.export_button = QPushButton("Export…")
        self.export_button.clicked.connect(self._export)
        for button in (
            self.validate_button,
            self.submit_button,
            self.review_button,
            self.approve_button,
            self.reject_button,
            self.revise_button,
            self.compare_button,
            self.export_button,
        ):
            actions.addWidget(button)
        self.redact_combo = QComboBox()
        self.redact_combo.addItems(["full fidelity", "redact source paths (path-redaction-v1)"])
        actions.addWidget(self.redact_combo)
        actions.addWidget(QLabel("Note/reason"))
        self.note_input = QLineEdit()
        self.note_input.setPlaceholderText("reasoned note (required by review/decision)")
        actions.addWidget(self.note_input)
        root.addLayout(actions)
        self.status_label = QLabel("No Procedure selected.")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        self._refresh_records()
        self._reload_programs()

    def _create(self) -> None:
        title = self.title_input.text().strip()
        author = self.author_input.text().strip()
        if not title or not author:
            self._notify("Title and author attribution are required.")
            return
        template = self.template_combo.currentData()
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                if template:
                    record = create_from_template(
                        service,
                        "procedure",
                        template,
                        content={
                            "title": title,
                            "code": self.code_input.text().strip() or None,
                            "created_by": author,
                            "well_id": self.well_input.text().strip() or None,
                            "description": self.purpose_input.toPlainText().strip(),
                        },
                    )
                else:
                    record = repo.create_procedure(
                        title=title,
                        code=self.code_input.text().strip(),
                        created_by=author,
                        well_id=self.well_input.text().strip() or None,
                        description=self.purpose_input.toPlainText().strip(),
                    )
                self._program_id = record.id
                self._record = repo.get_procedure(record.id)
            self._refresh_records()
            self._load_record_into_editor()
            self._notify(f"Created DRAFT Procedure rev {self._record.revision}.")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _save_purpose(self) -> None:
        """Edit record-level purpose/scope through the governed service boundary.

        Only the current DRAFT revision may change it; the same freshness token and
        DRAFT-only rules as every other authoring mutation apply.
        """
        if self._program_id is None:
            self._notify("Open a DRAFT Procedure first.")
            return
        description = self.purpose_input.toPlainText().strip()
        if not description:
            self._notify("Purpose & scope cannot be empty before review submission.")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                procedure = repo.get_procedure(self._program_id)
                service.update_record_content(
                    "procedure",
                    procedure.id,
                    expected_updated_at=self._token(session, procedure),
                    changes={"description": description},
                )
            self._load_record_into_editor()
            self._notify("Purpose & scope saved on the current DRAFT revision.")
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            self._error(exc)

    def _generate_from_program(self) -> None:
        """Create a DRAFT Procedure mirroring the selected Program revision's sections.

        Structure only: steps carry the section titles with placeholder instructions; the
        new Procedure is linked to that exact Program revision (LINKED, never auto-relinked).
        """
        title = self.title_input.text().strip()
        author = self.author_input.text().strip()
        if not title or not author:
            self._notify("Title and author attribution are required.")
            return
        program_id = self.program_combo.currentData()
        if not program_id:
            self._notify("Select a Program revision in the link panel first.")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                record = service.generate_procedure_from_program(
                    program_id,
                    title=title,
                    code=self.code_input.text().strip(),
                    created_by=author,
                )
                self._program_id = record.id
                self._record = repo.get_procedure(record.id)
            self._refresh_records()
            self._load_record_into_editor()
            self._notify(
                f"Generated DRAFT Procedure rev {self._record.revision} from exact Program "
                "revision (structure only, LINKED)."
            )
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _record_execution(self) -> None:
        if self._program_id is None:
            self._notify("Open a Procedure first.")
            return
        step_id = self._selected_step_id()
        if step_id is None:
            self._notify("Select a step in the step list first.")
            return
        performer = self.exec_performer_input.text().strip()
        if not performer:
            self._notify("Performed-by attribution is required.")
            return
        try:
            evidence = evidence_from_rows(self._evidence_rows())
            with _workspace_session(self._workspace()) as session:
                _repo, service = self._services(session)
                event = service.record_step_execution(
                    self._program_id,
                    step_id,
                    performed_by=performer,
                    outcome=self.exec_outcome_combo.currentText(),
                    note=self.exec_note_input.text().strip(),
                    evidence=evidence,
                )
            self._refresh_executions()
            self._notify(f"Execution recorded on step (append-only): {event['outcome']}.")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _execution_step_changed(self, *_args: Any) -> None:
        self._load_step()
        self._refresh_execution_policy()
        self._refresh_executions()

    def _set_execution_policy(self, link: dict[str, Any] | None = None) -> None:
        """Recompute the UI affordance from current domain state; the service rechecks it."""
        reason = ""
        if self._program_id is None or self._record is None:
            reason = "Open a Procedure revision first."
        elif not bool(self._record.is_current):
            reason = "Execution is blocked: this is a historical Procedure revision."
        elif str(self._record.status) != "APPROVED":
            reason = "Execution is blocked: this Procedure revision is not APPROVED."
        elif link is None or link.get("link_status") == "NONE":
            reason = (
                "Execution is blocked: link this Procedure to an exact current Program revision."
            )
        elif link.get("link_status") != "LINKED":
            reason = "Execution is blocked: the linked Program revision is stale; review and relink through authoring."
        elif self._selected_step_id() is None:
            reason = "Select a step in this exact Procedure revision to enable recording."
        self.exec_record_button.setEnabled(not reason)
        self.exec_policy_label.setText(
            reason
            or "Ready to record on the selected step. The service revalidates status and exact Program dependency. "
            "Performer text is declared attribution, not authenticated identity."
        )

    def _refresh_execution_policy(self) -> None:
        if self._program_id is None:
            self._set_execution_policy()
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                self._record = repo.get_procedure(self._program_id)
                link = service.procedure_program_link(self._program_id)
            self._set_execution_policy(link)
        except Exception as exc:  # noqa: BLE001 - fail closed when current state cannot be read
            self.exec_record_button.setEnabled(False)
            self.exec_policy_label.setText(
                f"Execution is blocked because current status could not be verified: {exc}"
            )

    def _refresh_executions(self) -> None:
        self.exec_list.clear()
        if self._program_id is None:
            return
        step_id = self._selected_step_id()
        if step_id is None:
            return
        try:
            with _workspace_session(self._workspace()) as session:
                _repo, service = self._services(session)
                events = service.list_step_executions(self._program_id, step_id)
        except Exception as exc:  # noqa: BLE001 - panel degrades without losing visible policy status
            self.exec_list.addItem(f"Execution history unavailable: {exc}")
            return
        for ev in events:
            evidence = ev.get("evidence") or []
            evidence_refs = [
                str(
                    item.get("source_reference")
                    or item.get("evidence_id")
                    or item.get("document_version_id")
                    or item.get("document_id")
                    or item.get("source_id")
                    or item.get("artifact_id")
                    or "reference"
                )
                for item in evidence
                if isinstance(item, dict)
            ]
            evidence_label = (
                f"; evidence: {', '.join(evidence_refs)}"
                if evidence_refs
                else "; no evidence references"
            )
            legacy_label = (
                " [LEGACY: mutable provenance, not append-only audit]"
                if ev.get("immutability_status") == "LEGACY_MUTABLE_STEP_PROVENANCE"
                else ""
            )
            item = QListWidgetItem(
                f"{ev.get('recorded_at', 'time unavailable')} — {ev.get('outcome')} by "
                f"{ev.get('performed_by', '?')}"
                + (f" ({ev.get('note')})" if ev.get("note") else "")
                + evidence_label
                + legacy_label
            )
            item.setToolTip(json.dumps(ev, ensure_ascii=False, indent=2, default=str))
            self.exec_list.addItem(item)

    def _reload_programs(self) -> None:
        self.program_combo.clear()
        try:
            with _workspace_session(self._workspace()) as session:
                repo, _service = self._services(session)
                programs = repo.list_programs()
        except Exception:  # noqa: BLE001 - no workspace yet
            return
        for row in programs:
            self.program_combo.addItem(
                f"{row.code or '-'} rev {row.revision} [{row.status}]", row.id
            )

    def _load_record_into_editor(self) -> None:
        if self._program_id is None:
            return
        with _workspace_session(self._workspace()) as session:
            repo, service = self._services(session)
            self._record = repo.get_procedure(self._program_id)
            steps = repo.list_procedure_steps(self._program_id)
            link = service.procedure_program_link(self._program_id)
        self.purpose_input.setPlainText(self._record.description or "")
        generation = next(
            (
                item
                for item in self._record.provenance or []
                if isinstance(item, dict) and item.get("event") == "generated_from_program"
            ),
            None,
        )
        mapping = generation.get("mapping", []) if generation else []
        if mapping:

            def render_mapping_entry(item: dict[str, Any]) -> str:
                line = (
                    f"{item.get('sequence')}. {item.get('section_key')} — "
                    f"{item.get('disposition')}; Program section completion="
                    f"{item.get('completion_state', 'UNKNOWN')}"
                    + (" [MISSING FROM PROGRAM]" if item.get("is_present") is False else "")
                    + (
                        f"; family={item.get('procedure_family')} v{item.get('procedure_family_version')}"
                        if item.get("procedure_family")
                        else ""
                    )
                    + f" — source: {item.get('source_reference') or 'not stated'}"
                )
                if item.get("provenance"):
                    section_sources = json.dumps(
                        item["provenance"],
                        ensure_ascii=False,
                        sort_keys=True,
                        default=str,
                    )
                    line += f"; section provenance={section_sources}"
                contexts = item.get("family_target_context", [])
                if contexts:
                    target_lines = []
                    for target in contexts:
                        values = (
                            ", ".join(
                                f"{value.get('field')}={value.get('value')} {value.get('unit')}"
                                for value in target.get("values", [])
                            )
                            or "no transferable values"
                        )
                        references = json.dumps(
                            target.get("source_references", []),
                            ensure_ascii=False,
                            sort_keys=True,
                            default=str,
                        )
                        target_lines.append(
                            f"{target.get('name')}: {values}; source provenance={references}"
                        )
                    line += (
                        " — section/family context only (not assigned to individual steps): "
                        + "; ".join(target_lines)
                    )
                else:
                    line += f"; explicit targets: {len(item.get('explicitly_associated_target_ids', []))}"
                return line

            self.source_mapping_text.setPlainText(
                f"Generated Procedure lifecycle: {self._record.status} "
                f"(revision {self._record.revision}; current={bool(self._record.is_current)}). "
                "The status above is separate from each Program section's completion state.\n\n"
                + "\n".join(render_mapping_entry(item) for item in mapping)
                + "\n\nSource-only/non-operational sections are not converted into instructions. "
                "Generated steps remain drafts requiring human technical completion and review."
            )
        else:
            self.source_mapping_text.setPlainText(
                "No generated Program mapping is attached to this Procedure revision."
            )
        self.step_list.clear()
        for s in steps:
            item = QListWidgetItem(
                f"{s.sequence}. {s.title} [{s.completion_state}]"
                + (" [HOLD]" if s.hold_point else "")
            )
            item.setData(Qt.ItemDataRole.UserRole, s.id)
            self.step_list.addItem(item)
        self.link_status_label.setText(str(link.get("link_status", "NONE")))
        status = str(link.get("link_status", "NONE"))
        self._set_execution_policy(link)
        self._refresh_executions()
        if status == "STALE":
            self.link_impact_label.setText(
                "Link impact: STALE — the linked Program revision is superseded. "
                "Review the linked revision's diff before relying on this procedure; "
                "the link is never auto-updated."
            )
        elif status == "LINKED":
            self.link_impact_label.setText(
                f"Link impact: LINKED to Program {link.get('program_code') or ''} "
                f"rev {link.get('program_revision')} [{link.get('program_status')}] "
                "(exact revision; no automatic relinking)."
            )
        else:
            self.link_impact_label.setText(
                "Link impact: NONE — no exact Program revision is linked."
            )
        self._notify(
            f"{self._record.code or '-'} rev {self._record.revision} — {self._record.status}"
            + (" (current)" if self._record.is_current else " (historical)")
        )

    def _selected_step_id(self) -> str | None:
        item = self.step_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _load_step(self) -> None:
        step_id = self._selected_step_id()
        if step_id is None or self._program_id is None:
            return
        with _workspace_session(self._workspace()) as session:
            repo, _service = self._services(session)
            steps = {s.id: s for s in repo.list_procedure_steps(self._program_id)}
        s = steps.get(step_id)
        if s is None:
            return
        self.step_title_input.setText(s.title)
        self.step_instructions_input.setPlainText(s.instructions or "")
        self.step_role_input.setText(s.responsible_role or "")
        self.step_equipment_input.setPlainText(s.equipment or "")
        self.step_preconditions_input.setPlainText(s.preconditions or "")
        self._set_parameter_rows(rows_from_parameters(s.parameters or []))
        self.step_expected_input.setPlainText(s.expected_result or "")
        self.step_acceptance_input.setPlainText(s.acceptance_criteria or "")
        self.step_evidence_input.setPlainText(s.evidence_required or "")
        self.step_safety_input.setPlainText(s.safety_controls or "")
        self.step_contingency_input.setPlainText(s.contingency or "")
        self.step_hold_check.setCurrentIndex(1 if s.hold_point else 0)
        state_index = self.step_state_combo.findText(s.completion_state)
        self.step_state_combo.setCurrentIndex(state_index if state_index >= 0 else 0)
        self.step_source_input.setText(s.source_reference or "")

    def _set_parameter_rows(self, rows: list[ParameterRow]) -> None:
        table = self.step_parameters_table
        table.setRowCount(0)
        for row in rows:
            self._append_parameter_row(row)

    def _on_add_parameter_clicked(self) -> None:
        # clicked() passes a bool; this wrapper keeps it out of the row argument.
        self._append_parameter_row()

    def _on_remove_parameter_clicked(self) -> None:
        self._remove_parameter_rows()

    def _append_parameter_row(self, row: ParameterRow | None = None) -> None:
        row = row or ParameterRow(name="", value_text="", unit="", source_reference="")
        table = self.step_parameters_table
        index = table.rowCount()
        table.insertRow(index)
        for column, text in enumerate((row.name, row.value_text, row.unit, row.source_reference)):
            cell = QTableWidgetItem(text)
            if column == 0:
                # Keep the original row (structured value, provenance) next to its name cell.
                cell.setData(Qt.ItemDataRole.UserRole, row)
            table.setItem(index, column, cell)

    def _parameter_rows(self) -> list[ParameterRow]:
        table = self.step_parameters_table
        rows: list[ParameterRow] = []
        for index in range(table.rowCount()):
            texts = []
            for column in range(4):
                item = table.item(index, column)
                texts.append(item.text() if item is not None else "")
            name_item = table.item(index, 0)
            original = name_item.data(Qt.ItemDataRole.UserRole) if name_item else None
            base = (
                original
                if isinstance(original, ParameterRow)
                else ParameterRow(name="", value_text="", unit="", source_reference="")
            )
            rows.append(
                replace(
                    base,
                    name=texts[0],
                    value_text=texts[1],
                    unit=texts[2],
                    source_reference=texts[3],
                )
            )
        return rows

    def _remove_parameter_rows(self) -> None:
        table = self.step_parameters_table
        selected = sorted({index.row() for index in table.selectionModel().selectedRows()})
        for index in reversed(selected):
            table.removeRow(index)

    def _on_add_evidence_clicked(self) -> None:
        self._append_evidence_row()

    def _on_remove_evidence_clicked(self) -> None:
        self._remove_evidence_rows()

    def _append_evidence_row(self, row: EvidenceRow | None = None) -> None:
        row = row or EvidenceRow(
            source_reference="", document_id="", document_version_id="", locator_text=""
        )
        table = self.exec_evidence_table
        index = table.rowCount()
        table.insertRow(index)
        for column, text in enumerate(
            (row.source_reference, row.document_id, row.document_version_id, row.locator_text)
        ):
            cell = QTableWidgetItem(text)
            if column == 0:
                cell.setData(Qt.ItemDataRole.UserRole, row)
            table.setItem(index, column, cell)

    def _evidence_rows(self) -> list[EvidenceRow]:
        table = self.exec_evidence_table
        rows: list[EvidenceRow] = []
        for index in range(table.rowCount()):
            texts = []
            for column in range(4):
                item = table.item(index, column)
                texts.append(item.text() if item is not None else "")
            name_item = table.item(index, 0)
            original = name_item.data(Qt.ItemDataRole.UserRole) if name_item else None
            base = (
                original
                if isinstance(original, EvidenceRow)
                else EvidenceRow(
                    source_reference="", document_id="", document_version_id="", locator_text=""
                )
            )
            rows.append(
                replace(
                    base,
                    source_reference=texts[0],
                    document_id=texts[1],
                    document_version_id=texts[2],
                    locator_text=texts[3],
                )
            )
        return rows

    def _remove_evidence_rows(self) -> None:
        table = self.exec_evidence_table
        selected = sorted({index.row() for index in table.selectionModel().selectedRows()})
        for index in reversed(selected):
            table.removeRow(index)

    def _add_step(self) -> None:
        if self._program_id is None:
            self._notify("Open or create a Procedure first.")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                procedure = repo.get_procedure(self._program_id)
                service.add_procedure_step(
                    procedure.id,
                    expected_updated_at=self._token(session, procedure),
                    title=f"Step {self.step_list.count() + 1}",
                    instructions="Enter controlled source-backed instruction text.",
                )
            self._load_record_into_editor()
            self._notify("Step added (DRAFT).")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _save_step(self) -> None:
        step_id = self._selected_step_id()
        if step_id is None or self._program_id is None:
            self._notify("Select a step to save.")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                procedure = repo.get_procedure(self._program_id)
                parameters = parameters_from_rows(self._parameter_rows())
                service.update_procedure_step(
                    procedure.id,
                    step_id,
                    expected_updated_at=self._token(session, procedure),
                    changes={
                        "title": self.step_title_input.text(),
                        "instructions": self.step_instructions_input.toPlainText(),
                        "responsible_role": self.step_role_input.text() or None,
                        "equipment": self.step_equipment_input.toPlainText() or None,
                        "preconditions": self.step_preconditions_input.toPlainText() or None,
                        "parameters": parameters,
                        "expected_result": self.step_expected_input.toPlainText() or None,
                        "acceptance_criteria": self.step_acceptance_input.toPlainText() or None,
                        "evidence_required": self.step_evidence_input.toPlainText() or None,
                        "safety_controls": self.step_safety_input.toPlainText() or None,
                        "contingency": self.step_contingency_input.toPlainText() or None,
                        "hold_point": self.step_hold_check.currentIndex() == 1,
                        "completion_state": self.step_state_combo.currentText(),
                        "source_reference": self.step_source_input.text() or None,
                    },
                )
            self._load_record_into_editor()
            self._notify("Step saved.")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _move_step(self, delta: int) -> None:
        step_id = self._selected_step_id()
        if step_id is None or self._program_id is None:
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                procedure = repo.get_procedure(self._program_id)
                steps = repo.list_procedure_steps(self._program_id)
                ordered = [s.id for s in steps]
                index = ordered.index(step_id)
                new_index = max(0, min(len(ordered) - 1, index + delta))
                if new_index != index:
                    ordered.insert(new_index, ordered.pop(index))
                    service.reorder_procedure_steps(
                        procedure.id,
                        expected_updated_at=self._token(session, procedure),
                        ordered_ids=ordered,
                    )
            self._load_record_into_editor()
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _link_program(self) -> None:
        if self._program_id is None:
            self._notify("Open a Procedure first.")
            return
        program_id = self.program_combo.currentData()
        if not program_id:
            self._notify("No Program revision available to link.")
            return
        author = self.author_input.text().strip() or "ui-author"
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                procedure = repo.get_procedure(self._program_id)
                service.link_procedure_to_program(
                    procedure.id,
                    program_id,
                    expected_updated_at=self._token(session, procedure),
                    by=author,
                    note="Linked from Procedure Builder UI",
                )
            self._load_record_into_editor()
            self._notify("Linked to exact Program revision (no automatic relinking).")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _validate(self) -> None:
        if self._program_id is None:
            self._notify("Open a Procedure first.")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                _repo, service = self._services(session)
                result = service.validate_procedure(self._program_id)
            self._notify(
                f"Structural validation: ready_for_review={result.get('ready_for_review')}; "
                f"missing={result.get('missing', [])}. Not a technical approval."
            )
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _submit(self) -> None:
        if self._program_id is None:
            self._notify("Open a Procedure first.")
            return
        author = self.author_input.text().strip() or "ui-author"
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = self._services(session)
                procedure = repo.get_procedure(self._program_id)
                service.submit(
                    "procedure",
                    procedure.id,
                    expected_updated_at=self._token(session, procedure),
                    by=author,
                )
            self._load_record_into_editor()
            self._notify("Submitted for review (submission is not approval).")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)

    def _export(self) -> None:
        if self._program_id is None:
            self._notify("Open a Procedure first.")
            return
        path, _selected = QFileDialog.getSaveFileName(
            self,
            "Export Procedure",
            "procedure.docx",
            "Documents (*.docx);;JSON (*.json);;HTML (*.html);;PDF (*.pdf)",
        )
        if not path:
            return
        fmt = path.rsplit(".", 1)[-1].lower()
        if fmt not in ("json", "html", "docx", "pdf"):
            fmt = "docx"
        try:
            with _workspace_session(self._workspace()) as session:
                _repo, service = self._services(session)
                result = export_record(
                    service,
                    "procedure",
                    self._program_id,
                    fmt=fmt,
                    out_path=path,
                    redact=self.redact_combo.currentIndex() == 1,
                )
            self._notify(f"Exported to {result['path']} ({result['format']}).")
        except Exception as exc:  # noqa: BLE001
            self._error(exc)


__all__ = ["ProcedureBuilderPage", "ProgramBuilderPage"]


class TemplateLibraryPage(QWidget):
    """Read-only browser for the versioned template families.

    Shows every immutable version per family with CURRENT/SUPERSEDED status. Old template
    versions are never edited or deleted here; the browser is display-only.
    """

    def __init__(self, current_workspace: Any) -> None:
        super().__init__()
        self._workspace = current_workspace
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "<b>Template library</b> — versioned structure-only templates. "
                "Templates never carry engineering values; old versions are immutable."
            )
        )
        self.family_list = QListWidget()
        self.family_list.currentItemChanged.connect(lambda *_: self._load_family())
        layout.addWidget(self.family_list)
        self.version_list = QListWidget()
        self.version_list.currentItemChanged.connect(lambda *_: self._load_version())
        layout.addWidget(self.version_list)
        self.detail_label = QLabel("Select a family.")
        self.detail_label.setWordWrap(True)
        layout.addWidget(self.detail_label)
        layout.addWidget(QLabel("Selected version — structure-only requirements and layout:"))
        self.version_detail = QTextEdit()
        self.version_detail.setReadOnly(True)
        self.version_detail.setPlainText("Select a version.")
        layout.addWidget(self.version_detail)
        self.reload_button = QPushButton("Reload")
        self.reload_button.clicked.connect(self._reload)
        layout.addWidget(self.reload_button)
        self._reload()

    def _reload(self) -> None:
        from ..engineering.templates import list_template_families

        self.family_list.clear()
        self.version_list.clear()
        self.version_detail.setPlainText("Select a version.")
        families = list_template_families()
        for name, fam in sorted(families.items()):
            item = QListWidgetItem(
                f"{name} — current v{fam['current_version']} ({len(fam['versions'])} version(s))"
            )
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.family_list.addItem(item)

    def _load_family(self) -> None:
        from ..engineering.templates import list_template_families

        item = self.family_list.currentItem()
        self.version_list.clear()
        if item is None:
            self.detail_label.setText("Select a family.")
            self.version_detail.setPlainText("Select a version.")
            return
        fam = list_template_families()[item.data(Qt.ItemDataRole.UserRole)]
        for v in fam["versions"]:
            vitem = QListWidgetItem(f"v{v['version']} [{v['status']}] — {v['note']}")
            vitem.setData(Qt.ItemDataRole.UserRole, v["version"])
            self.version_list.addItem(vitem)
        self.detail_label.setText(
            f"Family {fam['family']}: {fam['description']} "
            f"Current version: v{fam['current_version']}. All versions immutable."
        )
        if self.version_list.count():
            self.version_list.setCurrentRow(0)

    def _load_version(self) -> None:
        family_item = self.family_list.currentItem()
        version_item = self.version_list.currentItem()
        if family_item is None or version_item is None:
            self.version_detail.setPlainText("Select a version.")
            return
        family = family_item.data(Qt.ItemDataRole.UserRole)
        version = version_item.data(Qt.ItemDataRole.UserRole)
        try:
            self.version_detail.setPlainText(format_template_version_summary(family, version))
        except Exception as exc:  # noqa: BLE001 - displayed, not swallowed
            self.version_detail.setPlainText(describe_authoring_error(exc))


class SourceExtractionPage(QWidget):
    """Real source extraction -> DRAFT with side-by-side accept/edit/reject review.

    Two explicit paths are supported: the legacy registered plain-text document path, and a
    guided local-file path for native text/CSV/TSV, PDF text layer, DOCX and XLSX/XLSM/XLTX/XLTM.
    The local path never uses MinerU, OCR, a network service or a faked registered document
    version. Every extracted item keeps a hash-verified locator and stays
    EXTRACTED_UNVERIFIED until an author accepts or edits it.
    """

    def __init__(self, current_workspace: Any) -> None:
        super().__init__()
        self._workspace = current_workspace
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "<b>Source extraction</b> — creates a DRAFT from a registered plain-text "
                "document or a guided local file, then lets you accept/edit/reject each "
                "located item. Native text/CSV/PDF-text/DOCX/XLSX only; OCR/MinerU NOT QUALIFIED."
            )
        )
        form = QFormLayout()
        self.kind_combo = QComboBox()
        self.kind_combo.addItems(["program", "procedure"])
        self.document_input = QLineEdit()
        self.document_input.setPlaceholderText("document id (legacy registered-document path)")
        self.title_input = QLineEdit()
        self.code_input = QLineEdit()
        self.author_input = QLineEdit()
        self.author_input.setText("ui-actor")
        form.addRow("Kind", self.kind_combo)
        form.addRow("Document id", self.document_input)
        form.addRow("Title", self.title_input)
        form.addRow("Code", self.code_input)
        form.addRow("Author", self.author_input)
        layout.addLayout(form)

        import_box = QGroupBox("Guided local file import (PR #9 / B-005 bounded slice)")
        import_layout = QVBoxLayout(import_box)
        import_layout.addWidget(
            QLabel(
                "Supported: "
                + supported_import_formats()
                + ". No OCR, MinerU, legacy .doc, or inferred engineering values."
            )
        )
        file_row = QHBoxLayout()
        self.file_path_input = QLineEdit()
        self.file_path_input.setPlaceholderText("select a local source file")
        self.browse_button = QPushButton("Browse…")
        self.browse_button.clicked.connect(self._browse_source_file)
        file_row.addWidget(self.file_path_input)
        file_row.addWidget(self.browse_button)
        import_layout.addLayout(file_row)
        template_row = QHBoxLayout()
        template_row.addWidget(QLabel("Template"))
        self.import_template_combo = QComboBox()
        template_row.addWidget(self.import_template_combo)
        import_layout.addLayout(template_row)
        self.import_file_button = QPushButton("Import local file into new DRAFT")
        self.import_file_button.clicked.connect(self._import_local_file)
        import_layout.addWidget(self.import_file_button)
        layout.addWidget(import_box)

        self.extract_button = QPushButton("Extract registered document into new DRAFT")
        self.extract_button.clicked.connect(self._extract)
        layout.addWidget(self.extract_button)
        self.kind_combo.currentTextChanged.connect(lambda *_: self._reload_import_templates())
        self._reload_import_templates()

        self.item_list = QListWidget()
        self.item_list.currentItemChanged.connect(lambda *_: self._load_item())
        layout.addWidget(QLabel("Extracted items (EXTRACTED_UNVERIFIED until decided)"))
        layout.addWidget(self.item_list)

        review_box = QGroupBox("Side-by-side review")
        review_layout = QVBoxLayout(review_box)
        self.locator_label = QLabel("Select an item.")
        self.locator_label.setWordWrap(True)
        self.source_view = QTextEdit()
        self.source_view.setReadOnly(True)
        self.draft_view = QTextEdit()
        self.edit_input = QLineEdit()
        self.edit_input.setPlaceholderText("replacement text for EDIT")
        review_layout.addWidget(self.locator_label)
        review_layout.addWidget(QLabel("Source excerpt (locator-backed)"))
        review_layout.addWidget(self.source_view)
        review_layout.addWidget(QLabel("Draft text"))
        review_layout.addWidget(self.draft_view)
        review_layout.addWidget(self.edit_input)
        buttons = QHBoxLayout()
        self.accept_button = QPushButton("Accept (SOURCE_PROVIDED)")
        self.accept_button.clicked.connect(lambda: self._decide("accept"))
        self.edit_button = QPushButton("Edit + accept")
        self.edit_button.clicked.connect(lambda: self._decide("edit"))
        self.reject_button = QPushButton("Reject (stays unverified)")
        self.reject_button.clicked.connect(lambda: self._decide("reject"))
        for b in (self.accept_button, self.edit_button, self.reject_button):
            buttons.addWidget(b)
        review_layout.addLayout(buttons)
        layout.addWidget(review_box)
        self.status_label = QLabel("No extraction run.")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self._record_id: str | None = None

    def _workspace_root(self) -> Any:
        workspace = self._workspace()
        return getattr(workspace, "root", None)

    def _reload_import_templates(self) -> None:
        catalog = (
            PROGRAM_TEMPLATES if self.kind_combo.currentText() == "program" else PROCEDURE_TEMPLATES
        )
        previous = self.import_template_combo.currentData()
        self.import_template_combo.clear()
        for name in sorted(catalog):
            self.import_template_combo.addItem(name, name)
        default = (
            "professional_drilling_program_17_v2"
            if self.kind_combo.currentText() == "program"
            else "standard_operational_procedure_v2"
        )
        index = self.import_template_combo.findData(default)
        if index < 0 and previous:
            index = self.import_template_combo.findData(previous)
        if index >= 0:
            self.import_template_combo.setCurrentIndex(index)

    def _browse_source_file(self) -> None:
        patterns = " ".join(f"*{suffix}" for suffix in SUPPORTED_IMPORT_SUFFIXES)
        start = self.file_path_input.text().strip() or str(self._workspace_root() or "")
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "Select native source file",
            start,
            f"Supported sources ({patterns});;All files (*)",
        )
        if path:
            self.file_path_input.setText(path)

    def _import_local_file(self) -> None:
        from pathlib import Path

        path = self.file_path_input.text().strip()
        if not path:
            self.status_label.setText("Select a local source file first.")
            return
        kind = self.kind_combo.currentText()
        author_key = "author" if kind == "program" else "created_by"
        template = self.import_template_combo.currentData()
        try:
            with _workspace_session(self._workspace()) as session:
                _repo, service = _authoring_services(session)
                record = create_draft_from_local_file(
                    service,
                    kind,
                    path,
                    content={
                        "title": self.title_input.text().strip() or f"Draft from {Path(path).name}",
                        "code": self.code_input.text().strip(),
                        author_key: self.author_input.text().strip() or "ui-actor",
                    },
                    template=template,
                    workspace_root=self._workspace_root(),
                )
                session.flush()
                self._record_id = record.id
            self._reload_items()
            self.status_label.setText(
                f"DRAFT created from local file {Path(path).name} with "
                f"{self.item_list.count()} hash-verified items."
            )
        except Exception as exc:  # noqa: BLE001 - surfaced, not swallowed
            self.status_label.setText(describe_authoring_error(exc))

    def _extract(self) -> None:
        from ..engineering.source_to_draft import create_draft_from_document

        document_id = self.document_input.text().strip()
        try:
            with _workspace_session(self._workspace()) as session:
                _repo, service = _authoring_services(session)
                record = create_draft_from_document(
                    service,
                    self.kind_combo.currentText(),
                    document_id,
                    content={
                        "title": self.title_input.text().strip() or f"Draft from {document_id}",
                        "code": self.code_input.text().strip(),
                        "author"
                        if self.kind_combo.currentText() == "program"
                        else "created_by": self.author_input.text().strip(),
                    },
                    extract=True,
                    workspace_root=self._workspace_root(),
                )
                session.flush()
                self._record_id = record.id
            self._reload_items()
            self.status_label.setText(f"DRAFT created from {document_id} with located items.")
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(describe_authoring_error(exc))

    def _items(self) -> list[tuple[str, Any]]:
        if self._record_id is None:
            return []
        with _workspace_session(self._workspace()) as session:
            repo, _service = _authoring_services(session)
            if self.kind_combo.currentText() == "program":
                rows = repo.list_program_sections(self._record_id)
            else:
                rows = repo.list_procedure_steps(self._record_id)

        out = []
        for row in rows:
            prov = row.provenance or []
            if any(isinstance(p, dict) and p.get("extracted") for p in prov):
                out.append((row.id, row))
        return out

    def _reload_items(self) -> None:
        self.item_list.clear()
        from ..engineering.source_to_draft import extraction_disposition

        for item_id, row in self._items():
            title = getattr(row, "title", "")
            state = getattr(row, "completion_state", "EXTRACTED")
            disposition = extraction_disposition(row.provenance)
            item = QListWidgetItem(f"{row.sequence}. {title} [{state} / {disposition}]")
            item.setData(Qt.ItemDataRole.UserRole, item_id)
            self.item_list.addItem(item)

    def _selected_item_id(self) -> str | None:
        item = self.item_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _load_item(self) -> None:
        item_id = self._selected_item_id()
        if item_id is None:
            return
        for row_id, row in self._items():
            if row_id == item_id:
                prov = next(
                    p for p in (row.provenance or []) if isinstance(p, dict) and p.get("extracted")
                )
                loc = prov["locator"]
                from ..engineering.source_to_draft import (
                    extraction_disposition,
                    read_source_excerpt,
                )

                disposition = extraction_disposition(row.provenance)
                if is_local_file_locator(loc):
                    self.locator_label.setText(
                        f"Locator: file:{loc.get('path')} sha256:"
                        f"{str(loc.get('sha256', ''))[:12]} parser:{loc.get('parser')} "
                        f"ref:{loc.get('ref')} | disposition: {disposition}"
                    )
                    excerpt = read_local_file_excerpt(loc, workspace_root=self._workspace_root())
                    if excerpt.get("ok"):
                        self.source_view.setPlainText(
                            f"[hash-verified local file sha256:{excerpt['sha256'][:12]}]\n"
                            f"{excerpt['excerpt']}"
                        )
                    else:
                        self.source_view.setPlainText(
                            f"BLOCKED — local source unavailable: {excerpt.get('reason', 'unknown')}"
                        )
                    draft_text = (
                        getattr(row, "content", None) or getattr(row, "instructions", "") or ""
                    )
                    self.draft_view.setPlainText(draft_text)
                    if excerpt.get("ok") and draft_text != excerpt["excerpt"]:
                        self.status_label.setText(
                            "Draft text differs from the hash-verified local excerpt (edited)."
                        )
                    return
                self.locator_label.setText(
                    f"Locator: document:{loc.get('document_id')}#"
                    f"{loc.get('document_version_id', loc.get('version_id'))} "
                    f"sha256:{str(loc.get('sha256', ''))[:12]} "
                    f"lines {loc.get('line_start')}-{loc.get('line_end')} "
                    f"| disposition: {disposition}"
                )
                # Genuine source pane: re-read and hash-verify the registered source bytes,
                # never fabricate the excerpt from the candidate's own stored text.
                with _workspace_session(self._workspace()) as session:
                    _repo, service = _authoring_services(session)
                    excerpt = read_source_excerpt(
                        service,
                        str(loc.get("document_id")),
                        loc,
                        workspace_root=self._workspace_root(),
                    )
                if excerpt.get("ok"):
                    self.source_view.setPlainText(
                        f"[verified source excerpt sha256:{excerpt['sha256'][:12]}]\n"
                        f"{excerpt['excerpt']}"
                    )
                else:
                    self.source_view.setPlainText(
                        f"BLOCKED — source unavailable: {excerpt.get('reason', 'unknown')}"
                    )
                draft_text = getattr(row, "content", None) or getattr(row, "instructions", "") or ""
                self.draft_view.setPlainText(draft_text)
                if excerpt.get("ok") and draft_text != excerpt["excerpt"]:
                    self.status_label.setText(
                        "Draft text differs from the verified source excerpt (edited)."
                    )
                return

    def _decide(self, decision: str) -> None:
        from ..engineering.source_to_draft import decide_extracted_item

        item_id = self._selected_item_id()
        if item_id is None or self._record_id is None:
            self.status_label.setText("Select an extracted item first.")
            return
        try:
            with _workspace_session(self._workspace()) as session:
                repo, service = _authoring_services(session)
                kind = self.kind_combo.currentText()
                if kind == "program":
                    record = repo.get_program(self._record_id)
                    rows = repo.list_program_sections(self._record_id)
                else:
                    record = repo.get_procedure(self._record_id)
                    rows = repo.list_procedure_steps(self._record_id)
                row = next((item for item in rows if item.id == item_id), None)
                extracted = (
                    next(
                        (
                            p
                            for p in (row.provenance or [])
                            if isinstance(p, dict) and p.get("extracted")
                        ),
                        {},
                    )
                    if row is not None
                    else {}
                )
                locator = extracted.get("locator", {})
                kwargs = {
                    "decision": decision,
                    "expected_updated_at": service._token(record),
                    "by": self.author_input.text().strip() or "ui-actor",
                    "edited_text": self.edit_input.text() if decision == "edit" else None,
                }
                if is_local_file_locator(locator):
                    decide_local_file_item(service, kind, self._record_id, item_id, **kwargs)
                else:
                    decide_extracted_item(service, kind, self._record_id, item_id, **kwargs)
            self._reload_items()
            # keep the same item selected and refresh the side-by-side panes
            for i in range(self.item_list.count()):
                if self.item_list.item(i).data(Qt.ItemDataRole.UserRole) == item_id:
                    self.item_list.setCurrentRow(i)
                    break
            self._load_item()
            self.status_label.setText(f"Decision '{decision}' recorded with locator provenance.")
        except Exception as exc:  # noqa: BLE001
            self.status_label.setText(describe_authoring_error(exc))
