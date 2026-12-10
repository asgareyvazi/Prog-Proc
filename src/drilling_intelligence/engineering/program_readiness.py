"""Program readiness: which sections of one exact Program revision block approval.

This module is deliberately Qt-free and side-effect free. It reads the sections of one
exact ``DrillingProgram`` revision and answers a single question: may this revision be
approved, and if not, exactly which sections stop it?

It does not assess engineering adequacy. A section marked ``DRAFT`` or
``SOURCE_PROVIDED`` is not judged correct here; it is only not *structurally* blocking.
The rules are:

* ``MISSING`` and ``OWNER_DECISION_REQUIRED`` always block approval.
* ``EXTRACTED_UNVERIFIED`` blocks approval: a value lifted from a source document that no
  person has confirmed must not reach an approved program.
* ``DRAFT`` is reported as a warning, never silently treated as complete.
* A revision with zero sections is blocked; an empty program cannot be approved.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

BLOCKING_STATES: frozenset[str] = frozenset(
    {"MISSING", "OWNER_DECISION_REQUIRED", "EXTRACTED_UNVERIFIED"}
)
WARNING_STATES: frozenset[str] = frozenset({"DRAFT"})
KNOWN_STATES: frozenset[str] = frozenset(
    {
        "MISSING",
        "DRAFT",
        "SOURCE_PROVIDED",
        "EXTRACTED_UNVERIFIED",
        "TECHNICALLY_REVIEWED",
        "APPROVED",
        "NOT_APPLICABLE",
        "OWNER_DECISION_REQUIRED",
    }
)


@dataclass(frozen=True)
class SectionFinding:
    sequence: int
    section_key: str
    title: str
    completion_state: str

    def label(self) -> str:
        return f"{self.sequence}. {self.title} [{self.completion_state}]"


@dataclass(frozen=True)
class ProgramReadiness:
    program_id: str | None
    section_count: int
    blocking: tuple[SectionFinding, ...] = field(default_factory=tuple)
    warnings: tuple[SectionFinding, ...] = field(default_factory=tuple)

    @property
    def can_approve(self) -> bool:
        return self.section_count > 0 and not self.blocking

    def summary(self) -> str:
        if self.section_count == 0:
            return "Not ready: this revision has no sections."
        if self.blocking:
            return f"Not ready: {len(self.blocking)} blocking section(s)."
        if self.warnings:
            return f"Ready with {len(self.warnings)} DRAFT section(s) to confirm."
        return "Ready for approval (structural check only)."

    def refusal_message(self) -> str:
        if self.section_count == 0:
            return "Approval refused: this Program revision has no sections."
        lines = "; ".join(finding.label() for finding in self.blocking)
        return f"Approval refused: resolve blocking sections first - {lines}"


def _normalise_state(raw: Any) -> str:
    text = str(getattr(raw, "value", raw) or "").strip().upper()
    # An unknown state is treated as blocking: a typo must never look complete.
    return text if text in KNOWN_STATES else (text or "MISSING")


def evaluate_sections(sections: Iterable[Any], program_id: str | None = None) -> ProgramReadiness:
    """Evaluate section-like objects (``sequence``, ``section_key``, ``title``, ``completion_state``)."""
    blocking: list[SectionFinding] = []
    warnings: list[SectionFinding] = []
    rows = sorted(sections, key=lambda row: int(getattr(row, "sequence", 0) or 0))
    for row in rows:
        state = _normalise_state(getattr(row, "completion_state", None))
        finding = SectionFinding(
            sequence=int(getattr(row, "sequence", 0) or 0),
            section_key=str(getattr(row, "section_key", "") or ""),
            title=str(getattr(row, "title", "") or "(untitled)"),
            completion_state=state,
        )
        if state in BLOCKING_STATES or state not in KNOWN_STATES:
            blocking.append(finding)
        elif state in WARNING_STATES:
            warnings.append(finding)
    return ProgramReadiness(
        program_id=program_id,
        section_count=len(rows),
        blocking=tuple(blocking),
        warnings=tuple(warnings),
    )


def load_program_readiness(session: Any, program_id: str) -> ProgramReadiness:
    """Read the sections of one exact Program revision and evaluate them."""
    from sqlalchemy import select

    from ..database.models import ProgramSection

    rows = session.scalars(
        select(ProgramSection)
        .where(ProgramSection.program_id == program_id)
        .order_by(ProgramSection.sequence)
    ).all()
    return evaluate_sections(rows, program_id=program_id)


__all__ = [
    "BLOCKING_STATES",
    "KNOWN_STATES",
    "WARNING_STATES",
    "ProgramReadiness",
    "SectionFinding",
    "evaluate_sections",
    "load_program_readiness",
]
