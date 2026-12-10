"""Qt-free contracts for the Phase 3 Program readiness evaluator."""

from __future__ import annotations

from types import SimpleNamespace

from drilling_intelligence.engineering.program_readiness import evaluate_sections


def _section(sequence: int, state: str, title: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        sequence=sequence,
        section_key=f"s{sequence}",
        title=title or f"Section {sequence}",
        completion_state=state,
    )


def test_empty_program_cannot_be_approved() -> None:
    readiness = evaluate_sections([], program_id="p")
    assert not readiness.can_approve
    assert "no sections" in readiness.refusal_message()


def test_owner_decision_required_blocks_with_exact_list() -> None:
    readiness = evaluate_sections(
        [
            _section(2, "OWNER_DECISION_REQUIRED", "Casing Design"),
            _section(1, "SOURCE_PROVIDED", "Well Data"),
            _section(3, "MISSING", "Cementing"),
        ]
    )
    assert not readiness.can_approve
    assert [finding.title for finding in readiness.blocking] == ["Casing Design", "Cementing"]
    message = readiness.refusal_message()
    assert "2. Casing Design [OWNER_DECISION_REQUIRED]" in message
    assert "3. Cementing [MISSING]" in message


def test_extracted_unverified_blocks_approval() -> None:
    readiness = evaluate_sections([_section(1, "EXTRACTED_UNVERIFIED")])
    assert not readiness.can_approve


def test_unknown_state_is_blocking_never_complete() -> None:
    readiness = evaluate_sections([_section(1, "APROVED")])
    assert not readiness.can_approve


def test_draft_is_a_warning_not_a_block() -> None:
    readiness = evaluate_sections([_section(1, "DRAFT"), _section(2, "NOT_APPLICABLE")])
    assert readiness.can_approve
    assert len(readiness.warnings) == 1
    assert "DRAFT" in readiness.summary()


def test_complete_program_is_ready() -> None:
    readiness = evaluate_sections(
        [_section(1, "TECHNICALLY_REVIEWED"), _section(2, "SOURCE_PROVIDED"), _section(3, "APPROVED")]
    )
    assert readiness.can_approve
    assert readiness.summary().startswith("Ready for approval")


def test_enum_like_states_are_normalised() -> None:
    readiness = evaluate_sections([_section(1, SimpleNamespace(value="missing"))])  # type: ignore[arg-type]
    assert not readiness.can_approve
