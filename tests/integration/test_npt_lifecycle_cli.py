from __future__ import annotations

from sqlalchemy import select
from tests.fixtures.fieldops import ingest, promote, well_id_for
from tests.integration.test_cli_domain import call

from drilling_intelligence.database.models import NptRecord


def test_records_list_filters_npt_lifecycle_without_overloading_confirmation(workspace) -> None:
    """Lifecycle is its own NPT dimension; a filter must not rewrite confirmation."""
    ingest(workspace)
    promote(workspace)
    with workspace.database.session() as session:
        well_id = well_id_for(workspace, "A-3")
        row = session.scalar(
            select(NptRecord).where(NptRecord.well_id == well_id).order_by(NptRecord.id)
        )
        assert row is not None
        record_id = row.id
    transition = call(
        workspace,
        "records",
        "lifecycle",
        "--id",
        record_id,
        "--status",
        "OPEN",
        "--expected-status",
        "UNKNOWN",
        "--by",
        "test engineer",
        "--reason",
        "exercise the independent lifecycle filter",
    )
    assert transition["lifecycle_status"] == "OPEN"
    assert transition["status"] == "CANDIDATE"
    history = call(workspace, "records", "lifecycle-history", "--id", record_id)
    assert history["count"] == 1
    assert history["events"][0]["actor"] == "test engineer"

    open_rows = call(
        workspace,
        "records",
        "list",
        "--table",
        "npt",
        "--well",
        "A-3",
        "--lifecycle-status",
        "OPEN",
    )
    assert open_rows["count"] == 1
    assert open_rows["rows"][0]["lifecycle_status"] == "OPEN"
    assert open_rows["rows"][0]["status"] == "CANDIDATE"

    unknown_rows = call(
        workspace,
        "records",
        "list",
        "--table",
        "npt",
        "--well",
        "A-3",
        "--lifecycle-status",
        "UNKNOWN",
    )
    assert unknown_rows["count"] > 0
    assert all(row["lifecycle_status"] == "UNKNOWN" for row in unknown_rows["rows"])
    assert all(row["status"] == "CANDIDATE" for row in unknown_rows["rows"])
