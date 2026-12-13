"""Procedure execution is a governed immutable audit event, not mutable step provenance."""

from __future__ import annotations

from datetime import UTC

import pytest

from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.database.audit import AuditLog, AuditPolicyError
from drilling_intelligence.database.models import AuditEvent
from drilling_intelligence.engineering.authoring import EngineeringAuthoringService
from drilling_intelligence.engineering.repository import EngineeringRepository
from drilling_intelligence.wells.repository import WellRepository


def _stamp(row) -> str:
    return row.updated_at.isoformat()


def test_execution_events_require_approved_current_revision_and_are_append_only(session) -> None:
    well = WellRepository(session).create_well("EXEC-01")
    repository = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    program = repository.create_program(
        code="EXEC-DRP", title="Execution Program", author="planner", well_id=well.id
    )
    procedure = repository.create_procedure(
        code="EXEC-PROC",
        title="Approved fixture Procedure",
        description="Synthetic scope for immutable execution-event testing.",
        created_by="writer",
        well_id=well.id,
    )
    step = service.add_procedure_step(
        procedure.id,
        expected_updated_at=_stamp(procedure),
        sequence=1,
        title="Inspect equipment",
        instructions="Check the listed equipment against the controlled checklist.",
        responsible_role="driller",
        acceptance_criteria="Record each listed item as accepted or rejected.",
        completion_state="SOURCE_PROVIDED",
        provenance=[{"source_reference": "SYN-CHECK-01"}],
    )
    service.link_procedure_to_program(
        procedure.id,
        program.id,
        expected_updated_at=_stamp(procedure),
        by="writer",
        note="exact source revision",
    )

    with pytest.raises(ValidationError, match="current APPROVED"):
        service.record_step_execution(
            procedure.id,
            step.id,
            performed_by="operator-name",
            outcome="EXECUTED",
        )

    service.update_record_content(
        "procedure",
        procedure.id,
        expected_updated_at=_stamp(procedure),
        changes={"description": "Synthetic scope for immutable execution-event testing."},
    )
    service.submit("procedure", procedure.id, expected_updated_at=_stamp(procedure), by="writer")
    service.record_review(
        "procedure",
        procedure.id,
        expected_updated_at=_stamp(procedure),
        by="reviewer",
        note="Synthetic independent review fixture.",
    )
    service.decide(
        "procedure",
        procedure.id,
        expected_updated_at=_stamp(procedure),
        by="reviewer",
        approved=True,
        reason="Synthetic approval fixture only.",
    )

    with pytest.raises(ValidationError, match="requires a reason"):
        service.record_step_execution(
            procedure.id,
            step.id,
            performed_by="operator-name",
            outcome="DEVIATED",
        )
    with pytest.raises(ValidationError, match="must identify a source"):
        service.record_step_execution(
            procedure.id,
            step.id,
            performed_by="operator-name",
            outcome="EXECUTED",
            evidence=[{"locator": {"page": 1}}],
        )
    with pytest.raises(ValidationError, match="unknown document version"):
        service.record_step_execution(
            procedure.id,
            step.id,
            performed_by="operator-name",
            outcome="EXECUTED",
            evidence=[
                {
                    "source_reference": "SYN-DDR-01",
                    "document_version_id": "missing-version",
                }
            ],
        )

    step.provenance = [
        *(step.provenance or []),
        {
            "event": "execution_record",
            "step_id": step.id,
            "step_sequence": step.sequence,
            "performed_by": "legacy-declared-operator",
            "outcome": "NOT_EXECUTED",
            "note": "Legacy pre-audit evidence preserved for visibility.",
            "recorded_at": "2026-01-01T00:00:00+00:00",
        },
    ]
    session.flush()
    authored_provenance = list(repository.list_procedure_steps(procedure.id)[0].provenance or [])
    event = service.record_step_execution(
        procedure.id,
        step.id,
        performed_by="operator-name",
        outcome="DEVIATED",
        note="Synthetic deviation, not an operational record.",
        evidence=[
            {
                "source_reference": "SYN-DDR-01",
                "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
                "locator": {"page": 1, "row": 3},
                "custom_lineage": {"import_batch": "SYN-BATCH-01"},
            }
        ],
    )
    assert event["procedure_revision_id"] == procedure.id
    assert event["program_revision_id"] == program.id
    assert event["step_id"] == step.id
    assert event["event_schema_version"] == 1
    assert event["deviation_details"] == "Synthetic deviation, not an operational record."
    assert event["outcome"] == "DEVIATED"
    assert event["actor_identity_status"] == "DECLARED_ATTRIBUTION_NOT_AUTHENTICATED"
    assert event["evidence"] == [
        {
            "source_reference": "SYN-DDR-01",
            "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
            "locator": {"page": 1, "row": 3},
            "custom_lineage": {"import_batch": "SYN-BATCH-01"},
        }
    ]
    assert event["step_content_modified"] is False
    assert repository.list_procedure_steps(procedure.id)[0].provenance == authored_provenance

    persisted = service.list_step_executions(procedure.id, step.id)
    immutable_events = [
        item for item in persisted if item["immutability_status"] == "APPEND_ONLY_AUDIT_EVENT"
    ]
    legacy_events = [
        item
        for item in persisted
        if item["immutability_status"] == "LEGACY_MUTABLE_STEP_PROVENANCE"
    ]
    assert [item["audit_event_id"] for item in immutable_events] == [event["audit_event_id"]]
    assert len(legacy_events) == 1
    assert legacy_events[0]["performed_by"] == "legacy-declared-operator"
    trail = AuditLog(session).trail("procedure_step", step.id, limit=10)
    execution_audit = next(row for row in trail if row.id == event["audit_event_id"])
    assert execution_audit.action == "engineering.procedure_step_execution_recorded"
    stored_at = (
        execution_audit.at.replace(tzinfo=UTC)
        if execution_audit.at.tzinfo is None
        else execution_audit.at.astimezone(UTC)
    )
    assert stored_at.isoformat() == event["recorded_at"]

    session.commit()
    # The ORM append-only guard refuses both edit and deletion of the persisted event.
    execution_audit = session.get(AuditEvent, event["audit_event_id"])
    assert execution_audit is not None
    execution_audit.detail = {**execution_audit.detail, "outcome": "EXECUTED"}
    with pytest.raises(AuditPolicyError):
        session.flush()
    session.rollback()
    execution_audit = session.get(AuditEvent, event["audit_event_id"])
    assert execution_audit is not None
    session.delete(execution_audit)
    with pytest.raises(AuditPolicyError):
        session.flush()
    session.rollback()


def test_execution_is_blocked_when_linked_program_revision_is_stale(session) -> None:
    well = WellRepository(session).create_well("EXEC-STALE")
    repository = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    program = repository.create_program(
        code="EXEC-STALE-DRP", title="Program", author="writer", well_id=well.id
    )
    procedure = repository.create_procedure(
        code="EXEC-STALE-PROC",
        title="Procedure",
        description="Scope.",
        created_by="writer",
        well_id=well.id,
    )
    step = service.add_procedure_step(
        procedure.id,
        expected_updated_at=_stamp(procedure),
        sequence=1,
        title="Action",
        instructions="Controlled instruction.",
        responsible_role="driller",
        acceptance_criteria="Controlled acceptance criterion.",
        completion_state="SOURCE_PROVIDED",
    )
    service.link_procedure_to_program(
        procedure.id, program.id, expected_updated_at=_stamp(procedure), by="writer"
    )
    service.submit("procedure", procedure.id, expected_updated_at=_stamp(procedure), by="writer")
    service.record_review(
        "procedure",
        procedure.id,
        expected_updated_at=_stamp(procedure),
        by="reviewer",
        note="reviewed fixture",
    )
    service.decide(
        "procedure",
        procedure.id,
        expected_updated_at=_stamp(procedure),
        by="reviewer",
        approved=True,
        reason="approved fixture",
    )
    repository.revise_program(program.id, by="writer")

    with pytest.raises(ValidationError, match="exact linked Program revision is current"):
        service.record_step_execution(
            procedure.id,
            step.id,
            performed_by="operator-name",
            outcome="EXECUTED",
        )
    assert (
        session.query(AuditEvent)
        .filter_by(action="engineering.procedure_step_execution_recorded")
        .count()
        == 0
    )


def test_approved_procedure_without_exact_current_program_link_cannot_record_execution(
    session,
) -> None:
    well = WellRepository(session).create_well("EXEC-NO-LINK")
    repository = EngineeringRepository(session)
    service = EngineeringAuthoringService(session)
    procedure = repository.create_procedure(
        code="EXEC-NO-LINK-PROC",
        title="Procedure missing dependency",
        description="Synthetic approved Procedure without a Program dependency.",
        created_by="writer",
        well_id=well.id,
    )
    step = service.add_procedure_step(
        procedure.id,
        expected_updated_at=_stamp(procedure),
        sequence=1,
        title="Action",
        instructions="Controlled instruction.",
        responsible_role="driller",
        acceptance_criteria="Controlled acceptance criterion.",
        completion_state="SOURCE_PROVIDED",
    )
    service.submit("procedure", procedure.id, expected_updated_at=_stamp(procedure), by="writer")
    service.record_review(
        "procedure",
        procedure.id,
        expected_updated_at=_stamp(procedure),
        by="reviewer",
        note="Synthetic review fixture.",
    )
    service.decide(
        "procedure",
        procedure.id,
        expected_updated_at=_stamp(procedure),
        by="reviewer",
        approved=True,
        reason="Synthetic approval fixture only.",
    )

    with pytest.raises(ValidationError, match="exact linked current Program revision"):
        service.record_step_execution(
            procedure.id,
            step.id,
            performed_by="operator-name",
            outcome="EXECUTED",
        )
    assert (
        session.query(AuditEvent)
        .filter_by(action="engineering.procedure_step_execution_recorded")
        .count()
        == 0
    )
