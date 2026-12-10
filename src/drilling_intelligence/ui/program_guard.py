"""Phase 3 Program Builder hardening: persistent revision header and approval refusal.

``authoring_pages.py`` (85 KB) is not edited in this phase. The guard is installed on the
``ProgramBuilderPage`` class once, before any page is constructed, so that both button
connection styles (bound method captured at build time, or a lambda resolved at click time)
reach the guarded behaviour.

What the guard adds:

* a persistent header under the page title showing code, title, revision, status,
  current/superseded flag, declared attribution and the readiness summary;
* refusal of *approval* (``_do_decide(True)``) while any section is ``MISSING``,
  ``OWNER_DECISION_REQUIRED`` or ``EXTRACTED_UNVERIFIED``, or when the revision has no
  sections. The exact blocking list is shown in the status label and the header.

Rejection (``_do_decide(False)``), review, revise and compare are untouched.

The guard is reversible (``uninstall_program_guard``) so that tests can install it without
leaking a class-level patch into other test modules.

Known limit, recorded in DEVELOPMENT_STATUS.md: this is a UI-level gate. The service
layer gate (so the headless CLI is refused too) is a follow-up PR that edits
``engineering/authoring.py`` directly.
"""

from __future__ import annotations

from typing import Any

from ..engineering.program_readiness import ProgramReadiness, load_program_readiness

_INSTALLED_FLAG = "_progproc_phase3_guard_installed"
_ORIGINALS_ATTR = "_progproc_phase3_originals"


def _attribution(record: Any) -> str:
    parts: list[str] = []
    for attr, label in (
        ("created_by", "author"),
        ("reviewed_by", "reviewed by"),
        ("approved_by", "approved by"),
        ("approved_at", "approved at"),
    ):
        value = getattr(record, attr, None)
        if value not in (None, ""):
            parts.append(f"{label}: {value}")
    return " | ".join(parts) if parts else "attribution: none recorded"


def render_header_text(record: Any, readiness: ProgramReadiness | None) -> str:
    """Plain-text header for one exact Program revision (also used by tests)."""
    if record is None:
        return "No Program revision open."
    status = getattr(getattr(record, "status", None), "value", getattr(record, "status", "-"))
    current = "current" if getattr(record, "is_current", False) else "not current"
    line1 = (
        f"{getattr(record, 'code', None) or '-'} | {getattr(record, 'title', '') or '(untitled)'}"
        f" | rev {getattr(record, 'revision', '-')} | {status} | {current}"
    )
    line2 = _attribution(record)
    if readiness is None:
        return f"{line1}\n{line2}"
    line3 = readiness.summary()
    if readiness.blocking:
        line3 += " " + "; ".join(finding.label() for finding in readiness.blocking)
    return f"{line1}\n{line2}\n{line3}"


def _readiness_for(page: Any) -> ProgramReadiness | None:
    program_id = getattr(page, "_program_id", None)
    if not program_id:
        return None
    try:
        workspace = page._workspace()
    except Exception:  # noqa: BLE001 - no workspace open is a normal UI state
        return None
    with workspace.database.unit_of_work() as session:
        return load_program_readiness(session, program_id)


def _refresh_header(page: Any) -> None:
    header = getattr(page, "revision_header", None)
    if header is None:
        return
    try:
        readiness = _readiness_for(page)
    except Exception as exc:  # noqa: BLE001 - header must never break the editor
        base = render_header_text(getattr(page, "_record", None), None)
        header.setText(f"{base}\nReadiness unavailable: {exc}")
        return
    header.setText(render_header_text(getattr(page, "_record", None), readiness))


def install_program_guard() -> None:
    """Install the Phase 3 guard on ``ProgramBuilderPage``. Idempotent."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFrame, QLabel

    from .authoring_pages import ProgramBuilderPage

    if getattr(ProgramBuilderPage, _INSTALLED_FLAG, False):
        return

    original_build_ui = ProgramBuilderPage._build_ui
    original_load = ProgramBuilderPage._load_record_into_editor
    original_decide = ProgramBuilderPage._do_decide

    def _build_ui(self: Any) -> None:
        original_build_ui(self)
        header = QLabel("No Program revision open.")
        header.setObjectName("programRevisionHeader")
        header.setFrameShape(QFrame.Shape.StyledPanel)
        header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        header.setWordWrap(True)
        self.revision_header = header
        layout = self.layout()
        if layout is not None:
            layout.insertWidget(1, header)

    def _load_record_into_editor(self: Any) -> None:
        original_load(self)
        _refresh_header(self)

    def _do_decide(self: Any, approved: bool) -> None:
        if approved:
            try:
                readiness = _readiness_for(self)
            except Exception as exc:  # noqa: BLE001
                self._error(exc)
                return
            if readiness is not None and not readiness.can_approve:
                self._notify(readiness.refusal_message())
                _refresh_header(self)
                return
        original_decide(self, approved)

    setattr(
        ProgramBuilderPage,
        _ORIGINALS_ATTR,
        {
            "_build_ui": original_build_ui,
            "_load_record_into_editor": original_load,
            "_do_decide": original_decide,
        },
    )
    ProgramBuilderPage._build_ui = _build_ui
    ProgramBuilderPage._load_record_into_editor = _load_record_into_editor
    ProgramBuilderPage._do_decide = _do_decide
    setattr(ProgramBuilderPage, _INSTALLED_FLAG, True)


def uninstall_program_guard() -> None:
    """Restore the original ``ProgramBuilderPage`` methods. Safe to call when not installed."""
    from .authoring_pages import ProgramBuilderPage

    originals = getattr(ProgramBuilderPage, _ORIGINALS_ATTR, None)
    if not getattr(ProgramBuilderPage, _INSTALLED_FLAG, False) or not originals:
        return
    for name, function in originals.items():
        setattr(ProgramBuilderPage, name, function)
    delattr(ProgramBuilderPage, _ORIGINALS_ATTR)
    setattr(ProgramBuilderPage, _INSTALLED_FLAG, False)


__all__ = ["install_program_guard", "render_header_text", "uninstall_program_guard"]
