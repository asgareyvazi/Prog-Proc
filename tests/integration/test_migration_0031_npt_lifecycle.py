from __future__ import annotations

from sqlalchemy import text
from tests.fixtures.fieldops import register_wells, well_id_for

from drilling_intelligence.core.errors import ValidationError
from drilling_intelligence.database.migrations import current_revision, upgrade
from drilling_intelligence.database.models import NptRecord
from drilling_intelligence.operations.repository import OperationsRepository


def test_0031_adds_unknown_lifecycle_without_deriving_it_from_confirmation_or_duration(
    workspace,
) -> None:
    register_wells(workspace)
    well_id = well_id_for(workspace, "A-3")
    with workspace.database.session() as session:
        row = OperationsRepository(session).record_npt(
            well_id=well_id,
            category="other",
            description="synthetic migration fixture",
            duration_hours=2.5,
            status="CANDIDATE",
            lifecycle_status="OPEN",
            created_by="test",
        )
        row_id = row.id
        session.commit()

    engine = workspace.database.engine
    status = upgrade(engine, "0030", allow_downgrade=True)
    assert status.mode == "downgraded" and current_revision(engine) == "0030"
    with engine.connect() as connection:
        before = connection.execute(
            text("SELECT status, duration_hours FROM npt_record WHERE id=:id"), {"id": row_id}
        ).one()
    assert tuple(before) == ("CANDIDATE", 2.5)

    migrated = upgrade(engine, "head")
    assert migrated.current == "0031" and current_revision(engine) == "0031"
    with workspace.database.session() as session:
        restored = session.get(NptRecord, row_id)
        assert restored is not None
        assert restored.status == "CANDIDATE"
        assert restored.duration_hours == 2.5
        assert restored.lifecycle_status == "UNKNOWN"
        repo = OperationsRepository(session)
        assert repo.list_npt(well_id=well_id, lifecycle_status="OPEN") == []
        assert repo.list_npt(well_id=well_id, lifecycle_status="UNKNOWN") == [restored]


def test_npt_lifecycle_is_validated_and_separate_from_confirmation(workspace) -> None:
    register_wells(workspace)
    well_id = well_id_for(workspace, "A-3")
    with workspace.database.session() as session:
        repository = OperationsRepository(session)
        row = repository.record_npt(
            well_id=well_id,
            category="other",
            description="explicit lifecycle state",
            duration_hours=1.0,
            status="CANDIDATE",
            lifecycle_status="CLOSED",
            created_by="test",
        )
        session.flush()
        assert row.status == "CANDIDATE"
        assert row.lifecycle_status == "CLOSED"
        assert repository.list_npt(well_id=well_id, lifecycle_status="CLOSED") == [row]

        try:
            repository.record_npt(
                well_id=well_id,
                category="other",
                description="invalid lifecycle state",
                lifecycle_status="CANDIDATE",
                created_by="test",
            )
        except ValidationError as exc:
            assert "lifecycle_status" in str(exc)
        else:  # pragma: no cover - explicit validation gate
            raise AssertionError("confirmation vocabulary must not be accepted as event lifecycle")
