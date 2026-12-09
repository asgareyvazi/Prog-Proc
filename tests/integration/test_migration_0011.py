"""0010 → 0011: the BHA, bit record and directional survey domains.

The five tables are the persistence half of the V4 contracts, so the migration is checked the way a
schema change has to be: a workspace upgraded in place gets the tables, a workspace built fresh gets the
same tables, the downgrade takes exactly those tables away and leaves every other row alone, and the
upgrade can be replayed.  A migration that only passes ``create_all`` is a migration that has never been
applied to somebody's file.
"""

from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import MetaData, Table, create_engine, func, inspect, select, text
from sqlalchemy.engine import Engine

from drilling_intelligence.database.migrations import (
    METADATA_REVISION,
    heads,
    schema_diff,
    upgrade,
)

ROOT = Path(__file__).resolve().parents[2]
PREVIOUS_HEAD = "0010"
NEW_TABLES = ("bha_report", "bha_component", "bit_record", "survey_run", "survey_station")

#: Columns migrations after this one add.  Listed rather than ignored: a schema-parity test that
#: simply tolerated any drift would stop detecting the kind it exists for.
LATER_MIGRATION_COLUMNS = (
    "cost_item.document_id",  # 0013
    "cost_item.document_version_id",  # 0013
    "cost_item.is_current",  # 0013
    "lesson_learned.document_id",  # 0020
    "lesson_learned.document_version_id",  # 0020
    "lesson_learned.identity_key",  # 0020
    "lesson_learned.code_key",  # 0022
    "lesson_learned.prior_status",  # 0023
    "ddr_report.authoring_state",  # 0026
    "ddr_report.revision_group_id",  # 0026
    "ddr_report.revision_number",  # 0026
    "ddr_report.supersedes_report_id",  # 0026
    "ddr_report.is_current",  # 0026
    "well_operation.is_current",  # 0026
    "procedure_record.program_revision_id",  # 0028
    "procedure_record.program_link_status",  # 0028
    "npt_record.lifecycle_status",  # 0031
    "npt_record.lifecycle_event_id",  # 0032
)
#: Tables migrations after this one create.  Listed rather than tolerated, so a parity test still
#: detects a table that went missing rather than one that merely arrived late.
LATER_MIGRATION_TABLES = (  # includes 0032
    "intake_queue_item",  # 0024
    "intake_registration",  # 0025
    "ddr_activity",  # 0026
    "program_section",  # 0027
    "procedure_step",  # 0027
    "casing_run",  # 0014
    "cement_job",  # 0015
    "well_control_event",  # 0017
    "hse_incident",  # 0018
    "ddr_disposition",  # 0030
    "npt_lifecycle_event",  # 0032
    "mud_program_revision",  # 0033
    "mud_program_property",  # 0033
    "mud_rheology_test",  # 0033
    "mud_rheology_reading",  # 0033
    "hydraulic_case",  # 0033
    "hydraulic_case_segment",  # 0033
)


def build_legacy_database(engine: Engine) -> None:
    """A 0010 schema, which is where a workspace is before this migration."""
    status = upgrade(engine, PREVIOUS_HEAD)
    assert status.mode == "migrated" and status.current == PREVIOUS_HEAD, status.to_dict()
    tables = set(inspect(engine).get_table_names())
    assert not set(NEW_TABLES) & tables, sorted(set(NEW_TABLES) & tables)


def table_set(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def row_count(engine: Engine, relation: str) -> int:
    table = Table(relation, MetaData(), autoload_with=engine)
    with engine.connect() as connection:
        return int(connection.execute(select(func.count()).select_from(table)).scalar_one())


def columns(engine: Engine, table: str) -> set[str]:
    return {column["name"] for column in inspect(engine).get_columns(table)}


def index_names(engine: Engine, table: str) -> set[str]:
    return {index["name"] for index in inspect(engine).get_indexes(table)}


def unique_names(engine: Engine, table: str) -> set[str]:
    return {c["name"] for c in inspect(engine).get_unique_constraints(table)} | index_names(
        engine, table
    )


#: Tables a rollback past this revision legitimately drops: the ones it creates, plus the ones later
#: revisions create.  Everything else is exactly what a rollback must leave untouched.
SNAPSHOT_EXCLUDED = frozenset(NEW_TABLES) | frozenset(LATER_MIGRATION_TABLES) | {"alembic_version"}
SNAPSHOT_EXCLUDED_COLUMNS = {
    # Columns added by 0026 are deliberately outside this 0011 migration's preservation contract.
    "ddr_report": frozenset(
        {
            "authoring_state",
            "revision_group_id",
            "revision_number",
            "supersedes_report_id",
            "is_current",
        }
    ),
    "well_operation": frozenset({"is_current"}),
    "npt_record": frozenset({"lifecycle_status", "lifecycle_event_id"}),
}


def snapshot(engine: Engine) -> dict[str, list[tuple]]:
    """Rows in unaffected columns; later-revision columns are outside this migration's contract."""
    inspector = inspect(engine)
    with engine.connect() as connection:
        result = {}
        for table in sorted(table_set(engine) - SNAPSHOT_EXCLUDED):
            columns = [
                column["name"]
                for column in inspector.get_columns(table)
                if column["name"] not in SNAPSHOT_EXCLUDED_COLUMNS.get(table, frozenset())
            ]
            selected = ", ".join(f'"{name}"' for name in columns)
            result[table] = connection.execute(
                text(f'SELECT rowid, {selected} FROM "{table}" ORDER BY rowid')  # noqa: S608
            ).fetchall()
        return result


def test_the_revision_is_a_real_revision_of_a_single_headed_chain() -> None:
    # 0011 *was* the head when it was authored; 0012 has since superseded it.  The invariant worth
    # keeping is not "0011 is the head" - that is true of exactly one revision at a time - but that
    # the chain stays single-headed, that ``METADATA_REVISION`` tracks the real head, and that 0011
    # is still an addressable revision in it.  Asserting the literal head instead would make every
    # future migration break this file for no gain.
    assert heads() == [METADATA_REVISION], heads()
    assert METADATA_REVISION > "0011", METADATA_REVISION
    assert len(list((ROOT / "migrations" / "versions").glob("*_0011_*.py"))) == 1


def test_0011_adds_hardware_tables_without_mutating_existing_rows(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy-with-audit.db'}")
    try:
        build_legacy_database(engine)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO audit_event (id, actor, action, subject_type, subject_id, detail, at) "
                    "VALUES ('audit-pre-0011', 'operator', 'baseline', 'workspace', 'ws-1', "
                    "'{\"migration\":\"0010\"}', '2026-01-01 00:00:00')"
                )
            )
        before = snapshot(engine)
        status = upgrade(engine, "0011")
        assert status.mode == "migrated" and status.current == "0011", status.to_dict()
        assert snapshot(engine) == before, (
            "0011 must not rewrite any row from the pre-existing schema"
        )
        for table in NEW_TABLES:
            assert row_count(engine, table) == 0
        assert upgrade(engine, heads()[0]).current == heads()[0]
        assert schema_diff(engine) == {
            "missing_tables": [],
            "extra_tables": [],
            "missing_columns": [],
            "extra_columns": [],
        }
    finally:
        engine.dispose()


def test_the_upgrade_creates_the_five_tables_with_the_columns_the_models_declare(tmp_path) -> None:
    from drilling_intelligence.database.models import Base

    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    try:
        build_legacy_database(engine)
        status = upgrade(engine, "0011")
        assert status.mode == "migrated" and status.current == "0011", status.to_dict()
        assert set(NEW_TABLES) <= table_set(engine)

        for table in NEW_TABLES:
            assert columns(engine, table) == {
                column.name for column in Base.metadata.tables[table].columns
            }, table
        # Nothing else in the schema moved, apart from what later revisions legitimately add.
        assert schema_diff(engine) == {
            "missing_tables": sorted(LATER_MIGRATION_TABLES),
            "extra_tables": [],
            "missing_columns": sorted(LATER_MIGRATION_COLUMNS),
            "extra_columns": [],
        }, "0011 is intentionally before the later migrations"
        # The parity claim - a migrated file and a fresh ``create_all`` describe the same schema -
        # is about the *head* of the chain, not about 0011: a later revision that adds a column
        # would otherwise be reported here as drift.
        assert upgrade(engine, heads()[0]).current == heads()[0]
        assert schema_diff(engine) == {
            "missing_tables": [],
            "extra_tables": [],
            "missing_columns": [],
            "extra_columns": [],
        }, "a migrated file and a fresh create_all must describe the same schema"
    finally:
        engine.dispose()


def test_identity_uniqueness_and_the_indexes_the_queries_need(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    try:
        build_legacy_database(engine)
        upgrade(engine, "0011")
        for table in NEW_TABLES:
            uniques = unique_names(engine, table)
            assert f"uq_{table}_identity" in uniques, (table, sorted(uniques))
        for table, expected in (
            ("bha_report", {"ix_bha_report_well", "ix_bha_report_version", "ix_bha_report_number"}),
            (
                "bha_component",
                {"ix_bha_component_report", "ix_bha_component_well", "ix_bha_component_version"},
            ),
            ("bit_record", {"ix_bit_record_well", "ix_bit_record_version", "ix_bit_record_number"}),
            ("survey_run", {"ix_survey_run_well", "ix_survey_run_version"}),
            (
                "survey_station",
                {"ix_survey_station_run", "ix_survey_station_well", "ix_survey_station_version"},
            ),
        ):
            missing = expected - index_names(engine, table)
            assert not missing, (table, sorted(missing))
    finally:
        engine.dispose()


def test_the_migrated_indexes_match_the_models_column_for_column(tmp_path) -> None:
    """An index whose columns are in a different order is a different index.

    ``schema_diff`` compares table and column names, so it cannot see this: a migration that created
    ``(is_current, well_id)`` where the model declares ``(well_id, is_current)`` would pass every other
    parity check and still plan the well-scoped listing differently on a migrated file than on a fresh
    one.  This migration shipped with exactly that drift on four of the five tables, which is why the
    column order is compared here and not left to the name match above.
    """
    from drilling_intelligence.database.models import Base

    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    try:
        build_legacy_database(engine)
        upgrade(engine, "0011")
        for table in NEW_TABLES:
            declared = {
                index.name: [column.name for column in index.columns]
                for index in Base.metadata.tables[table].indexes
            }
            migrated = {
                index["name"]: list(index["column_names"])
                for index in inspect(engine).get_indexes(table)
            }
            assert declared == migrated, (table, declared, migrated)
    finally:
        engine.dispose()


def test_a_promoted_corpus_survives_a_current_head_schema_check(workspace) -> None:
    """Real promoted engineering data remains stable when an already-current workspace is reopened.

    Historical 0011 creation is tested above using a true 0010 schema. Runtime code must only operate
    after the workspace is migrated to the current model head, so this test does not downgrade a live
    workspace and then use current ORM mappings against a deliberately older schema.
    """
    from tests.fixtures.fieldops import fetch, ingest, promote

    from drilling_intelligence.database.models import MudMeasurement, MudReport, NptRecord

    assert upgrade(workspace.database.engine, heads()[0]).up_to_date
    ingest(workspace)
    summary = promote(workspace)
    assert summary["outcomes"]["error"] == 0, summary["outcomes"]
    mud_before = fetch(workspace, MudMeasurement)
    assert mud_before, "the workspace must hold real promoted engineering rows"
    npt_before = len(fetch(workspace, NptRecord))

    before = snapshot(workspace.database.engine)
    status = upgrade(workspace.database.engine, heads()[0])
    assert status.up_to_date and status.current == heads()[0], status.to_dict()
    assert snapshot(workspace.database.engine) == before, (
        "the schema check must not touch existing data"
    )

    mud_after = fetch(workspace, MudMeasurement)
    assert [(row.identity_key, row.value) for row in mud_after] == [
        (row.identity_key, row.value) for row in mud_before
    ], "promoted mud rows must remain identical across a current-head schema check"
    assert len(fetch(workspace, NptRecord)) == npt_before
    with workspace.database.read_only() as session:
        assert len(list(session.scalars(MudReport.__table__.select()))) == 1
        from drilling_intelligence.database.integrity import check_operational_integrity

        assert check_operational_integrity(session) == []


def test_the_downgrade_removes_exactly_the_new_tables_and_keeps_every_other_row(workspace) -> None:
    """Rolling 0011 back loses the hardware history - loudly, and only that.

    The downgrade drops five tables that hold promoted engineering records, so it is not reversible
    without re-promoting.  What it must not do is take anything else with it: a rollback that also
    disturbed the mud report, the NPT records or the documents would be an outage, not a rollback.
    """
    from tests.fixtures.fieldops import promote, register_wells, well_id_for
    from tests.fixtures.generate import build_v4_forensic_corpus

    from drilling_intelligence.ingestion.pipeline import IngestionPipeline

    register_wells(workspace)
    corpus = workspace.root / "corpus"
    build_v4_forensic_corpus(corpus)
    result = IngestionPipeline(
        settings=workspace.settings,
        workspace_root=workspace.root,
        database=workspace.database,
    ).run(root=corpus, well_id=well_id_for(workspace, "A-3"))
    assert result.ok, result.error
    summary = promote(workspace)
    assert summary["counts"]["bha_component"]["created"] == 6, summary["counts"]
    assert summary["counts"]["bit_record"]["created"] == 2
    assert summary["counts"]["survey_station"]["created"] == 5

    engine = workspace.database.engine
    before = snapshot(engine)
    status = upgrade(engine, PREVIOUS_HEAD, allow_downgrade=True)
    assert status.mode == "downgraded" and status.current == PREVIOUS_HEAD, status.to_dict()
    assert not set(NEW_TABLES) & table_set(engine), sorted(set(NEW_TABLES) & table_set(engine))
    assert snapshot(engine) == before, "a rollback must not disturb any other table"

    again = upgrade(engine, "0011")
    assert again.mode == "migrated" and again.current == "0011", again.to_dict()
    assert set(NEW_TABLES) <= table_set(engine)
    with engine.connect() as connection:
        # The tables come back empty: a downgrade is not a backup.
        assert connection.execute(text("select count(*) from bha_report")).scalar_one() == 0
        assert connection.execute(text("select count(*) from survey_station")).scalar_one() == 0


def test_a_fresh_workspace_and_an_upgraded_one_describe_the_same_schema(tmp_path) -> None:
    """``create_all`` and the migration chain must agree, or the tests are not testing production."""
    from drilling_intelligence.database.models import Base

    fresh = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    migrated = create_engine(f"sqlite:///{tmp_path / 'migrated.db'}")
    try:
        Base.metadata.create_all(fresh)
        build_legacy_database(migrated)
        assert upgrade(migrated, heads()[0]).current == heads()[0]
        assert schema_diff(migrated) == {
            "missing_tables": [],
            "extra_tables": [],
            "missing_columns": [],
            "extra_columns": [],
        }
        # ``alembic_version`` is the migration bookkeeping table; ``create_all`` has no reason to have one.
        assert table_set(fresh) == table_set(migrated) - {"alembic_version"}
        for table in NEW_TABLES:
            assert columns(fresh, table) == columns(migrated, table), table
    finally:
        fresh.dispose()
        migrated.dispose()


def test_the_upgrade_is_replayable(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    try:
        build_legacy_database(engine)
        assert upgrade(engine, "0011").mode == "migrated"
        rows = snapshot(engine)
        again = upgrade(engine, "0011")
        # Replaying an already-applied revision must not disturb a single row.
        assert snapshot(engine) == rows
        # ``up_to_date`` means "at the head of the chain", not "at the revision I asked for" - it is
        # literally ``current == head``.  So sitting at 0011 is now a revision *behind*, and saying
        # so is the point of the field: a workspace must be able to report that it is stale.  The
        # old assertion pinned "0011 is the head", which silently conflated the two.
        assert again.current == "0011"
        assert again.head == heads()[0]
        assert again.up_to_date is (again.current == again.head)
        assert upgrade(engine, heads()[0]).up_to_date is True
    finally:
        engine.dispose()


def test_offline_sql_for_this_migration_is_renderable(tmp_path) -> None:
    """``--sql`` has to produce this migration: that is how a DBA reviews it before running it."""
    import os
    import subprocess
    import sys

    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "DRILLINTEL_DATABASE__URL": f"sqlite:///{tmp_path / 'offline.db'}",
    }
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            "alembic.ini",
            "upgrade",
            f"{PREVIOUS_HEAD}:head",
            "--sql",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    for table in NEW_TABLES:
        assert f"CREATE TABLE {table}" in completed.stdout, table
    # No table may disappear.  A blanket "no DROP TABLE" would be wrong now that 0016 rebuilds
    # ``cost_item`` to attach the two foreign keys 0013 could not add - SQLite cannot add a
    # constraint in place, so a rebuild is the only way, and a rebuild creates the replacement
    # under an ``_alembic_tmp_`` name, copies the rows, drops the old table and renames.  What must
    # hold is the thing this check is really about: every table dropped here is recreated here.
    sql = completed.stdout
    dropped = set(re.findall(r"DROP TABLE (?:IF EXISTS )?(\S+?)[;(]", sql))
    created = {
        name.removeprefix("_alembic_tmp_") for name in re.findall(r"CREATE TABLE (\S+?) \(", sql)
    }
    assert dropped <= created, sorted(dropped - created)
