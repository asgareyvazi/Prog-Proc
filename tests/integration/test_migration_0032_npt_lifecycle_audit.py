from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from tests.fixtures.fieldops import register_wells, well_id_for

from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.database.migrations import current_revision, upgrade
from drilling_intelligence.database.models import NptLifecycleEvent, NptRecord
from drilling_intelligence.operations.repository import OperationsRepository
from drilling_intelligence.operations.service import OperationalService


def _npt(workspace, *, lifecycle_status="UNKNOWN") -> str:
    register_wells(workspace)
    with workspace.database.session() as session:
        row = OperationsRepository(session).record_npt(
            well_id=well_id_for(workspace, "A-3"),
            category="other",
            description="synthetic lifecycle audit fixture",
            duration_hours=1.25,
            status="CANDIDATE",
            lifecycle_status=lifecycle_status,
            created_by="test-fixture",
        )
        session.commit()
        return row.id


def test_npt_lifecycle_transition_is_attributed_immutable_and_stale_guarded(workspace) -> None:
    record_id = _npt(workspace)
    operations = OperationalService.for_workspace(workspace)

    with pytest.raises(ValidationError, match="lifecycle_status"):
        operations.list_npt(well_id=well_id_for(workspace, "A-3"), lifecycle_status="CANDIDATE")

    opened = operations.transition_npt_lifecycle(
        record_id,
        "open",
        expected_status="unknown",
        actor="drilling-engineer",
        reason="synthetic operational start confirmed by daily report",
    )
    assert opened["lifecycle_status"] == "OPEN"
    assert opened["status"] == "CANDIDATE"  # review/confirmation remains independent

    with pytest.raises(ValidationError, match="changed since it was loaded"):
        operations.transition_npt_lifecycle(
            record_id,
            "CLOSED",
            expected_status="UNKNOWN",
            actor="stale-client",
            reason="must be refused",
        )

    operations.transition_npt_lifecycle(
        record_id,
        "CLOSED",
        expected_status="OPEN",
        actor="drilling-engineer",
        reason="synthetic activity resolved",
    )
    operations.transition_npt_lifecycle(
        record_id,
        "OPEN",
        expected_status="CLOSED",
        actor="supervisor",
        reason="event explicitly reopened after new evidence",
    )
    history = operations.npt_lifecycle_history(record_id)
    assert [row["created_at"] for row in history] == sorted(row["created_at"] for row in history)
    assert len({row["created_at"] for row in history}) == len(history)
    assert [(row["from_status"], row["to_status"]) for row in history] == [
        ("UNKNOWN", "OPEN"),
        ("OPEN", "CLOSED"),
        ("CLOSED", "OPEN"),
    ]
    assert history[-1]["actor"] == "supervisor"
    assert "new evidence" in history[-1]["reason"]

    # The database rejects both invalid vocabulary and lifecycle changes that bypass the audit API.
    with (
        pytest.raises(IntegrityError, match="invalid NPT lifecycle state"),
        workspace.database.engine.begin() as connection,
    ):
        connection.execute(
            text("UPDATE npt_record SET lifecycle_status='CANDIDATE' WHERE id=:id"),
            {"id": record_id},
        )
    with (
        pytest.raises(IntegrityError, match="matching audited event"),
        workspace.database.engine.begin() as connection,
    ):
        connection.execute(
            text("UPDATE npt_record SET lifecycle_status='CLOSED' WHERE id=:id"),
            {"id": record_id},
        )

    event_id = history[-1]["id"]
    with (
        pytest.raises(IntegrityError, match="invalid NPT lifecycle transition event"),
        workspace.database.engine.begin() as connection,
    ):
        connection.execute(
            text(
                "INSERT INTO npt_lifecycle_event "
                "(id, npt_record_id, from_status, to_status, actor, reason, created_at, updated_at) "
                "VALUES ('invalid-event', :record_id, 'OPEN', 'UNKNOWN', 'operator', 'invalid edge', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"record_id": record_id},
        )

    with (
        pytest.raises(IntegrityError, match="append-only"),
        workspace.database.engine.begin() as connection,
    ):
        connection.execute(
            text("UPDATE npt_lifecycle_event SET reason='rewritten' WHERE id=:id"),
            {"id": event_id},
        )
    with (
        pytest.raises(IntegrityError, match="append-only"),
        workspace.database.engine.begin() as connection,
    ):
        connection.execute(text("DELETE FROM npt_lifecycle_event WHERE id=:id"), {"id": event_id})


def test_0032_downgrade_keeps_current_state_but_drops_transition_history(workspace) -> None:
    record_id = _npt(workspace)
    operations = OperationalService.for_workspace(workspace)
    operations.transition_npt_lifecycle(
        record_id,
        "OPEN",
        expected_status="UNKNOWN",
        actor="test-engineer",
        reason="synthetic transition for downgrade contract",
    )

    engine = workspace.database.engine
    down = upgrade(engine, "0031", allow_downgrade=True)
    assert down.mode == "downgraded" and current_revision(engine) == "0031"
    with sqlite3.connect(engine.url.database) as connection:
        names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
        assert "npt_lifecycle_event" not in names
        columns = {row[1] for row in connection.execute("PRAGMA table_info(npt_record)")}
        assert "lifecycle_status" in columns
        assert "lifecycle_event_id" not in columns
        assert (
            connection.execute(
                "SELECT lifecycle_status FROM npt_record WHERE id=?", (record_id,)
            ).fetchone()[0]
            == "OPEN"
        )

    up = upgrade(engine, "head")
    assert up.current == "0033" and current_revision(engine) == "0033"
    with workspace.database.session() as session:
        row = session.get(NptRecord, record_id)
        assert row is not None and row.lifecycle_status == "OPEN"
        assert row.lifecycle_event_id is None
        assert session.query(NptLifecycleEvent).filter_by(npt_record_id=record_id).count() == 0
