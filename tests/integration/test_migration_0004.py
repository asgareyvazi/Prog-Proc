"""0003 → 0004: the engineering domain's sixteen tables, on a file that already holds work.

``tests/integration/test_migration_0003.py`` covers the same ground one revision back.  What this file
insists on is the properties only *this* migration can break:

*   the migrated schema is the schema the models describe - table for table, index for index, unique
    constraint for unique constraint, foreign key for foreign key.  An index that exists in the models and
    not in the revision is invisible to ``schema_diff``, which compares columns; it shows up as a field
    engineer waiting four seconds for a well query over 40,000 NPT rows;
*   a workspace that already has documents, wells and knowledge is untouched by the upgrade - byte for
    byte, and again after the downgrade and the way back up;
*   the constraints are real on a migrated file, not only on a freshly created one: the CHECK that keeps a
    5×5 score inside 1..5 and the partial unique that keeps one revision of a code current are both
    exercised here, because a repository's validation is not the database's;
*   and the deviation is on the record: ``ddr_report.report_date`` stays nullable, which is exactly what the
    brief asked not to allow and exactly what a report that writes "14 June 2025" in prose requires.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import MetaData, Table, column, create_engine, func, inspect, select, text
from sqlalchemy import table as sqltable
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from drilling_intelligence.core.ids import new_id
from drilling_intelligence.database.migrations import heads, schema_diff, upgrade

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 1, 1, tzinfo=UTC)

#: The tables 0004 adds, in the order the migration declares them.
NEW_TABLES = (
    "ddr_report",
    "well_operation",
    "well_event",
    "npt_record",
    "problem_occurrence",
    "procedure_record",
    "drilling_program",
    "program_target",
    "risk_record",
    "lesson_learned",
    "best_practice",
    "recommendation",
    "field_pattern",
    "rig",
    "service_company",
    "cost_item",
)

#: Indexes whose absence a column comparison cannot see and a query feels immediately.
IMPORTANT_INDEXES = (
    "ix_npt_well_start",
    "ix_npt_category",
    "ix_problem_well",
    "ix_problem_type_time",
    "ix_ddr_report_well_date",
    "ix_event_well_time",
    "ix_operation_well_start",
    "ix_pattern_field",
    "ix_lesson_scope",
    "ix_cost_well_category",
)
#: Business uniqueness, stated by name so a typo in the migration is a failing test and not a duplicate row.
IMPORTANT_UNIQUES = (
    "uq_ddr_report_version_well",
    "uq_npt_identity",
    "uq_procedure_code_revision",
    "uq_program_code_revision",
    "uq_risk_code_revision",
    "uq_lesson_code_revision",
    "uq_recommendation_signature",
    "uq_pattern_signature",
    "uq_rig_name",
    "uq_service_company_name",
)


def build_legacy_database(engine: Engine) -> None:
    """A 0003 schema, before the domain exists at all."""
    status = upgrade(engine, "0003")
    assert status.mode == "migrated" and status.current == "0003", status.to_dict()
    tables = MetaData()
    tables.reflect(bind=engine)
    assert "npt_record" not in tables.tables and "ddr_report" not in tables.tables, (
        "the point of the test is that the domain tables do not exist yet"
    )


def seed_legacy_data(url: str) -> None:
    """A hierarchy and two knowledge facts, written by the code that owns them.

    Going through the repositories rather than inserting literal rows means this is a workspace in the
    sense the application means: a project, a field, a well, a hole section with a planned and an actual
    depth, and facts about it.  If 0004 damaged a pre-existing table - repointed a foreign key, dropped an
    index, rewrote a default - it shows up here.
    """
    from drilling_intelligence.database.session import Database
    from drilling_intelligence.knowledge.entities import EntityRef
    from drilling_intelligence.knowledge.facts import KnowledgeFact
    from drilling_intelligence.knowledge.repository import KnowledgeRepository
    from drilling_intelligence.wells.repository import WellRepository

    database = Database.from_url(url)
    try:
        with database.session() as session:
            wells = WellRepository(session)
            wells.get_or_create_workspace("/legacy", name="Legacy Field")
            project = wells.get_or_create_project("North Cormorant")
            field = wells.get_or_create_field("North Cormorant", project=project)
            well = wells.create_well("A-3", project_id=project.id, field_id=field.id)
            # Written with SQL rather than through ``WellRepository``: this database is deliberately
            # still at 0003, and the ORM's ``WellSection`` carries the provenance columns 0009 adds, so
            # a mapped INSERT would name columns this schema legitimately does not have yet.  The
            # columns below are exactly the ones 0003 declares, which is the point of the fixture -
            # a workspace written before the domain existed.
            section_id = "sec-legacy-0003"
            session.execute(
                text(
                    "INSERT INTO well_section (id, well_id, sequence, name, hole_size_in,"
                    " top_depth_value, top_depth_unit, bottom_depth_value, bottom_depth_unit,"
                    " planned_duration_days, actual_duration_days, planned_mud_weight_unit,"
                    " actual_mud_weight_unit, created_at, updated_at)"
                    " VALUES (:id, :well_id, 1, '8 1/2 in', 8.5, 9000.0, 'ft', 9850.0, 'ft',"
                    " 12.0, 14.5, 'ppg', 'ppg', :now, :now)"
                ),
                {"id": section_id, "well_id": str(well.id), "now": NOW},
            )

            session.flush()
            repository = KnowledgeRepository(session)
            subject = EntityRef("well", str(well.id), label="A-3")
            for predicate, value, unit in (
                ("mud_weight", 10.2, "ppg"),
                ("hole_depth", 9850.0, "ft"),
            ):
                repository.manual_fact(
                    KnowledgeFact(
                        subject=subject,
                        predicate=predicate,
                        value_type="quantity",
                        original_value=f"{value} {unit}",
                        original_unit=unit,
                        value=value,
                        unit=unit,
                        normalized_value=value,
                        normalized_unit=unit,
                        text=f"{value} {unit}",
                        status="ACTIVE",
                        valid_from=NOW,
                    )
                )
            # The edge is written directly for the same reason the section was: validating an endpoint
            # loads the mapped row, and this database is still at 0003.  The row stored is byte-for-byte
            # the one ``create_knowledge_relation`` would have written for these arguments, which is what
            # the later snapshot comparison reads.
            session.execute(
                text(
                    "INSERT INTO knowledge_relation (id, source_type, source_id, relation,"
                    " target_type, target_id, weight, provenance, note, created_at, updated_at)"
                    " VALUES (:id, 'well', :well_id, 'WELL_HAS_SECTION', 'well_section', :section_id,"
                    " 1.0, '[]', :note, :now, :now)"
                ),
                {
                    "id": new_id("rel"),
                    "well_id": str(well.id),
                    "section_id": section_id,
                    "note": "the hierarchy the legacy workspace already stated",
                    "now": NOW,
                },
            )
            session.commit()
    finally:
        database.dispose()


def snapshot(engine: Engine) -> dict[str, list[tuple]]:
    """Every row the legacy workspace holds, across the tables 0003 already had.

    Query only the fixed table/column contract below. Avoid broad SQLAlchemy reflection here: the
    database includes an unrelated SQLite expression index that older SQLAlchemy warns it cannot
    reflect, and snapshot collection does not need index reflection at all.
    """
    wanted = {
        "project": ("name", "code", "status"),
        "field": ("name", "basin", "project_id"),
        "well": ("id", "name", "project_id", "field_id", "lifecycle_status"),
        "well_section": ("id", "well_id", "sequence", "name", "hole_size_in"),
        "knowledge_item": ("id", "predicate", "value", "unit", "status", "origin"),
        "knowledge_relation": ("id", "source_type", "relation", "target_type"),
    }
    available = set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        result = {}
        for name, columns in wanted.items():
            if name not in available:
                continue
            relation = sqltable(name, *(column(column_name) for column_name in columns))
            statement = select(*(relation.c[column_name] for column_name in columns)).order_by(
                relation.c[columns[0]]
            )
            result[name] = list(connection.execute(statement).all())
        return result


def names(engine: Engine, method: str, relation: str) -> set[str]:
    if method in {"get_indexes", "get_unique_constraints"}:
        # SQLite catalog inspection avoids SQLAlchemy's unsupported expression-index reflection.
        quoted = '"' + relation.replace('"', '""') + '"'
        with engine.connect() as connection:
            rows = connection.exec_driver_sql(f"PRAGMA index_list({quoted})").all()
            if method == "get_indexes":
                return {str(row[1]) for row in rows if str(row[3]) == "c"}
            ddl = connection.exec_driver_sql(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
                (relation,),
            ).scalar_one_or_none()
            if not ddl:
                return set()
            constraint_pattern = re.compile(
                r"""\bCONSTRAINT\s+(?:"([^"]+)"|`([^`]+)`|\[([^]]+)\]|"""
                r"""([A-Za-z_][A-Za-z0-9_]*))\s+UNIQUE\s*\(([^)]*)\)""",
                re.IGNORECASE,
            )
            unique_indexes: set[tuple[str, ...]] = set()
            for row in rows:
                if str(row[3]) != "u" or not bool(row[2]):
                    continue
                index_name = '"' + str(row[1]).replace('"', '""') + '"'
                index_columns = connection.exec_driver_sql(f"PRAGMA index_info({index_name})").all()
                unique_indexes.add(tuple(str(column[2]) for column in index_columns))
            declared = set()
            for match in constraint_pattern.finditer(str(ddl)):
                name = next(group for group in match.groups()[:4] if group is not None)
                columns = tuple(part.strip().strip('"`[]') for part in match.group(5).split(","))
                if columns in unique_indexes:
                    declared.add(name)
            return declared
    getter = getattr(inspect(engine), method)
    return {item["name"] for item in getter(relation) if item.get("name")}


def table(engine: Engine, name: str):
    """Return the declared table shape without reflecting unrelated expression indexes."""
    from drilling_intelligence.database.models import Base

    assert name in Base.metadata.tables
    return Base.metadata.tables[name]


def count(engine: Engine, relation: str) -> int:
    """How many rows a table holds, without writing its name into a SQL string."""
    with engine.connect() as connection:
        return int(
            connection.execute(select(func.count()).select_from(sqltable(relation))).scalar_one()
        )


def migrated_engine(tmp_path: Path, *, seeded: bool = False) -> Engine:
    """A 0003 workspace taken up to head: the state a real file reaches after this migration."""
    path = tmp_path / "migrated.db"
    url = f"sqlite:///{path}"
    engine = create_engine(url)
    build_legacy_database(engine)
    engine.dispose()
    if seeded:
        seed_legacy_data(url)
    engine = create_engine(url)
    status = upgrade(engine, "head")
    assert status.up_to_date and status.current == heads()[0], status.to_dict()
    return engine


def test_the_upgrade_creates_every_table_the_models_declare(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    try:
        build_legacy_database(engine)
        initial_missing = [
            name for name in schema_diff(engine)["missing_tables"] if name in NEW_TABLES
        ]
        assert sorted(initial_missing) == sorted(NEW_TABLES), schema_diff(engine)

        status = upgrade(engine, "0004")
        assert status.mode == "migrated" and status.current == "0004", status.to_dict()

        tables = set(inspect(engine).get_table_names())
        assert set(NEW_TABLES) <= tables, sorted(set(NEW_TABLES) - tables)
        # "The migrations describe the models" is a claim about the *head* of the chain, not about 0004:
        # a migration added later widens a legacy table, and comparing at 0004 would report that as a
        # defect in the schema rather than as the gap this test is not trying to close.
        forward = upgrade(engine, heads()[0])
        assert forward.current == heads()[0] and forward.mode == "migrated", forward.to_dict()
        assert schema_diff(engine) == {
            "missing_tables": [],
            "extra_tables": [],
            "missing_columns": [],
            "extra_columns": [],
        }
        indexes = {
            name for relation in NEW_TABLES for name in names(engine, "get_indexes", relation)
        }
        assert set(IMPORTANT_INDEXES) <= indexes, sorted(set(IMPORTANT_INDEXES) - indexes)
        constraints = {
            name
            for relation in NEW_TABLES
            for name in (*names(engine, "get_unique_constraints", relation), *indexes)
        }
        assert set(IMPORTANT_UNIQUES) <= constraints, sorted(set(IMPORTANT_UNIQUES) - constraints)
    finally:
        engine.dispose()


@pytest.mark.parametrize("relation", NEW_TABLES)
def test_the_migrated_schema_matches_the_models_index_for_index(tmp_path, relation: str) -> None:
    """Migration 0004 and ``create_all`` have to produce the same table, not two similar ones.

    A new workspace is created from the models; an existing one is upgraded.  If the two differ - an index
    the migration forgot, a foreign key with the wrong ``ondelete``, a CHECK that exists in Python and not
    in SQL - then the same query means different things depending on how a workspace was made, which is the
    kind of difference that stays invisible until two answers disagree.  One parameter per table so a
    failure names the table instead of a dict.
    """
    from drilling_intelligence.database.models import Base

    migrated = migrated_engine(tmp_path)
    from_models = create_engine(f"sqlite:///{tmp_path / 'from-models.db'}")
    try:
        Base.metadata.create_all(from_models, tables=[Base.metadata.tables[relation]])
        for getter in (
            "get_indexes",
            "get_unique_constraints",
            "get_foreign_keys",
            "get_check_constraints",
        ):
            assert names(migrated, getter, relation) == names(from_models, getter, relation), (
                f"{relation}: {getter} differs between the migrated schema and the models"
            )
        assert {c["name"] for c in inspect(migrated).get_columns(relation)} == {
            c["name"] for c in inspect(from_models).get_columns(relation)
        }, f"{relation}: the columns differ"
    finally:
        from_models.dispose()
        migrated.dispose()


def test_an_existing_workspace_is_left_alone_by_the_new_tables(tmp_path) -> None:
    """Sixteen tables added next door, and not one byte of the old data changed.

    This is what the owner of a legacy workspace actually cares about: their wells and their facts are
    still there, still valid, still reachable - and the knowledge graph they already built is the one the
    new tables link into, rather than a second one to keep in step.
    """
    from drilling_intelligence.database.session import Database
    from drilling_intelligence.operations.repository import OperationsRepository
    from drilling_intelligence.wells.repository import WellRepository

    path = tmp_path / "survivor.db"
    url = f"sqlite:///{path}"
    engine = create_engine(url)
    try:
        build_legacy_database(engine)
    finally:
        engine.dispose()
    seed_legacy_data(url)

    engine = create_engine(url)
    try:
        before = snapshot(engine)
        assert before["well"] and before["well_section"], "the fixture is meant to have data in it"
        assert len(before["knowledge_item"]) == 2
        assert before["knowledge_relation"], "the legacy workspace has edges to keep"

        upgrade(engine, "0004")
        assert snapshot(engine) == before, (
            "0004 rewrote a row in a table it was only meant to add to"
        )
        for relation in NEW_TABLES:
            assert count(engine, relation) == 0, (
                f"{relation} was backfilled, and nothing in this migration is allowed to invent a record"
            )
        # Current ORM repositories are exercised only after the current schema head is applied.
        upgrade(engine, heads()[0])
    finally:
        engine.dispose()

    # The migrated file is a working workspace, not a schema.  And the one thing the domain must never do
    # is date a day nobody dated: a report whose date is prose is stored with the prose.
    database = Database.from_url(url)
    try:
        with database.session() as session:
            well = WellRepository(session).find_well("A-3")
            assert well is not None, "the well registry cannot read its own table after the upgrade"
            report = OperationsRepository(session).register_report(
                well_id=str(well.id), report_date_text="14 June 2025", summary="legacy day"
            )
            assert report.report_date is None, (
                "a day with no parseable date is stored as no date plus the wording, never as a guess"
            )
            session.commit()
        with database.session() as session:
            reports = table(session.get_bind(), "ddr_report")
            stored = session.execute(
                select(reports.columns.report_date, reports.columns.report_date_text)
            ).all()
            assert stored == [(None, "14 June 2025")], stored
            assert (
                session.scalar(
                    select(func.count()).select_from(table(session.get_bind(), "knowledge_item"))
                )
                == 2
            )
    finally:
        database.dispose()

    engine = create_engine(url)
    try:
        assert snapshot(engine) == before
    finally:
        engine.dispose()


def test_the_constraints_the_repositories_rely_on_are_real_on_a_migrated_file(tmp_path) -> None:
    """The database says no too - and it says no on a file that was upgraded rather than created.

    Each of these is also enforced by a repository, which is exactly why it is in the schema: a bug in
    either layer, or a row edited by hand, meets the same constraint.  The bad rows are written through the
    ORM rather than a hand-typed column list, because the mapper applies the schema's own defaults
    (``duration_basis``, ``description``) - so what fails here is the CHECK or the partial unique, and not
    my guess at what a legal row needs.
    """
    from sqlalchemy.orm import Session

    from drilling_intelligence.database.models import NptRecord, ProcedureRecord, RiskRecord

    engine = migrated_engine(tmp_path, seeded=True)
    try:
        with engine.connect() as connection:
            wells = table(engine, "well")
            well_id = connection.execute(select(wells.columns.id).limit(1)).scalar_one()

        code = "PROC-STALL"
        with Session(engine) as session:
            # A 5x5 scale is a 5x5 scale, whatever a spreadsheet said.
            session.add(
                RiskRecord(
                    id=new_id("risk"),
                    title="lost circulation",
                    probability=6,
                    impact=3,
                    scale="MATRIX_5X5",
                )
            )
            with pytest.raises(IntegrityError, match="ck_risk_record_probability_scale"):
                session.flush()
            session.rollback()

            # A negative duration cannot be stored: a minus half hour is a claim, not a rounding error.
            session.add(
                NptRecord(
                    id=new_id("npt"),
                    well_id=well_id,
                    category="other",
                    description="stuck bit, reaming",
                    duration_hours=-1.0,
                )
            )
            with pytest.raises(IntegrityError, match="ck_npt_record_duration_not_negative"):
                session.flush()
            session.rollback()

            # One code, one current revision - a partial unique index, not an application convention.  Note
            # that SQLite reports the violation against ``procedure_record.code``: the index's own name does
            # not appear in the message, which is why the match is on the table and the proof is below.
            # Rev 1 goes in and stays; rev 2, marked current as well, is the row the index refuses.
            # They cannot both be added before the flush, because a rollback of a failed flush discards the
            # whole pending set - and then this test would prove nothing about which side was refused.
            session.add(
                ProcedureRecord(
                    id=new_id("proc"),
                    title="clean the hole",
                    code=code,
                    revision=1,
                    is_current=True,
                )
            )
            session.commit()
            session.add(
                ProcedureRecord(
                    id=new_id("proc"),
                    title="clean the hole",
                    code=code,
                    revision=2,
                    is_current=True,
                )
            )
            with pytest.raises(IntegrityError, match="procedure_record"):
                session.flush()
            session.rollback()

        assert count(engine, "risk_record") == 0, "a refused row leaves nothing behind"
        assert count(engine, "npt_record") == 0
        with engine.connect() as connection:
            procedures = table(connection, "procedure_record")
            current = connection.execute(
                select(func.count()).select_from(procedures).where(procedures.columns.code == code)
            ).scalar_one()
        assert current == 1, "the first revision stayed and the second was refused"
    finally:
        engine.dispose()


def test_the_downgrade_removes_the_domain_and_keeps_the_workspace(tmp_path) -> None:
    """Rolling back is the exact inverse: the sixteen tables go, the wells and knowledge stay.

    The order matters in that direction too - tables have to be dropped in dependency order - so this also
    proves ``downgrade`` was written that way, and that a person who upgraded, decided against it and rolled
    back is left with the workspace they had rather than a half-removed schema.
    """
    path = tmp_path / "reverse.db"
    url = f"sqlite:///{path}"
    engine = create_engine(url)
    try:
        build_legacy_database(engine)
    finally:
        engine.dispose()
    seed_legacy_data(url)

    engine = create_engine(url)
    try:
        upgrade(engine, "0004")
        before = snapshot(engine)
        # Use the actual 0004 table shape; ORM metadata describes the later 0031 head.
        migration_metadata = MetaData()
        npt_table = Table("npt_record", migration_metadata, autoload_with=engine)
        well_table = Table("well", migration_metadata, autoload_with=engine)
        with engine.begin() as connection:
            connection.execute(
                npt_table.insert().values(
                    id=new_id("npt"),
                    well_id=connection.execute(select(well_table.columns.id).limit(1)).scalar_one(),
                    category="other",
                    description="trip time",
                    duration_hours=1.5,
                    duration_basis="STATED",
                    root_cause_status="UNKNOWN",
                    immediate_cause_status="UNKNOWN",
                    cost_impact_unit="USD",
                    status="CANDIDATE",
                    origin="MANUAL",
                    created_by="migration-test",
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
            )
        assert count(engine, "npt_record") == 1

        status = upgrade(engine, "0003", allow_downgrade=True)
        assert status.mode == "downgraded" and status.current == "0003", status.to_dict()
        tables = set(inspect(engine).get_table_names())
        assert not set(NEW_TABLES) & tables, sorted(set(NEW_TABLES) & tables)
        assert snapshot(engine) == before, "downgrading the schema must not downgrade the data"
        diff = schema_diff(engine)
        assert sorted(diff["missing_tables"]) == sorted(
            (
                *NEW_TABLES,
                "problem_definition",
                "mud_report",
                "mud_measurement",
                # 0011: the V4 hardware and geometry domains.
                "bha_report",
                "bha_component",
                "bit_record",
                "survey_run",
                "survey_station",
                # 0014/0015: the casing and cement domain tables.
                "casing_run",
                "cement_job",
                # 0017/0018: the well-control and HSE domain tables.
                "well_control_event",
                "hse_incident",
                # 0024/0025: cross-cutting operator intake and registration metadata.
                "intake_queue_item",
                "intake_registration",
                # 0026: authoring activity is a separate durable table.
                "ddr_activity",
                # 0027: structured authoring children.
                "program_section",
                "procedure_step",
                # 0030: append-only DDR candidate dispositions.
                "ddr_disposition",
                # 0032: attributed NPT lifecycle transitions.
                "npt_lifecycle_event",
                # 0033: Mud Program, rheology and saved hydraulics workspaces.
                "mud_program_revision",
                "mud_program_property",
                "mud_rheology_test",
                "mud_rheology_reading",
                "hydraulic_case",
                "hydraulic_case_segment",
            )
        ), diff

        again = upgrade(engine, heads()[0])
        assert again.mode == "migrated" and again.current == heads()[0], again.to_dict()
        assert snapshot(engine) == before
        # Back at head, so the file has to be indistinguishable from a database the models built.
        assert schema_diff(engine) == {
            "missing_tables": [],
            "extra_tables": [],
            "missing_columns": [],
            "extra_columns": [],
        }
        # The domain row the downgrade removed with its table does not come back - and nothing duplicates
        # the rows the migration never touched.
        assert count(engine, "npt_record") == 0
    finally:
        engine.dispose()


def test_offline_sql_for_this_migration_creates_sixteen_tables(tmp_path) -> None:
    """``--sql`` has to render this migration, because that is how a DBA reviews it before running it.

    Nothing in 0004 rewrites a row, so the generated script is the honest statement of what the migration
    does: sixteen ``CREATE TABLE``s, their indexes, and the partial uniques that carry the one-current
    rule.  A ``CREATE UNIQUE INDEX ... WHERE`` that SQLite accepts and PostgreSQL rejects would be caught
    here, on the SQL, rather than on someone's server.
    """
    env = dict(os.environ, DRILLINTEL_DATABASE__URL=f"sqlite:///{tmp_path / 'offline.db'}")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(ROOT / "alembic.ini"),
            "upgrade",
            "0003:0004",
            "--sql",
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-1500:]
    script = result.stdout
    for relation in NEW_TABLES:
        assert f"CREATE TABLE {relation} (" in script, f"{relation} is not in the generated SQL"
    assert "CREATE INDEX ix_npt_well_start" in script
    assert "CREATE UNIQUE INDEX uq_procedure_one_current" in script
    assert "WHERE is_current" in script, (
        "the one-current rule has to be in the SQL, not only in Python"
    )
    assert "ck_npt_record_duration_not_negative" in script or "duration_minutes >= 0" in script

    down = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(ROOT / "alembic.ini"),
            "downgrade",
            "0004:0003",
            "--sql",
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert down.returncode == 0, down.stderr[-800:]
    for relation in NEW_TABLES:
        assert f"DROP TABLE {relation}" in down.stdout, (
            f"{relation} is left behind by the downgrade"
        )
    assert "DROP TABLE knowledge_item" not in down.stdout, (
        "the downgrade removes only what 0004 added"
    )


def test_the_record_paths_work_on_a_migrated_workspace(tmp_path) -> None:
    """The point of the tables is that the code writes and reads them - on a file that was *upgraded*.

    A freshly created database proves the models; a migrated one proves 0004 produced the same table, with
    the defaults, checks and indexes the repositories assume.  The read is the summary path a person would
    actually run rather than a hand-written ``select``, so a column the migration typed differently from the
    model - a duration stored as text, say - fails here instead of in a report.
    """
    from drilling_intelligence.database.session import Database
    from drilling_intelligence.operations.repository import OperationsRepository
    from drilling_intelligence.wells.repository import WellRepository

    path = tmp_path / "records.db"
    url = f"sqlite:///{path}"
    engine = create_engine(url)
    try:
        build_legacy_database(engine)
        upgrade(engine, "0004")
        upgrade(engine, heads()[0])
    finally:
        engine.dispose()

    database = Database.from_url(url)
    try:
        with database.session() as session:
            wells = WellRepository(session)
            project = wells.get_or_create_project("North Cormorant")
            field = wells.get_or_create_field("North Cormorant", project=project)
            well = wells.create_well("MIGRATED-1", project_id=project.id, field_id=field.id)
            operations = OperationsRepository(session)
            report = operations.register_report(
                well_id=str(well.id),
                report_date=datetime(2025, 6, 13, tzinfo=UTC),
                summary="one day, after the upgrade",
            )
            operations.record_npt(
                well_id=str(well.id),
                category="stuck_pipe",
                duration_hours=22.25,
                started_at=datetime(2025, 6, 13, 2, 0, tzinfo=UTC),
                report_id=str(report.id),
            )
            operations.record_npt(
                well_id=str(well.id),
                category="stuck_pipe",
                duration_hours=6.5,
                duration_text="the evening",
                report_id=str(report.id),
            )
            session.commit()
        with database.session() as session:
            summary = OperationsRepository(session).record_summary(field_id=str(field.id))
            # The migration interprets nothing: two rows, the hours the file stated, one of them undated,
            # and both still CANDIDATE because no person has confirmed them.
            assert summary["npt"]["rows"] == 2, summary
            assert summary["npt"]["total_hours"] == pytest.approx(28.75), summary
            assert summary["npt"]["undated"] == 1, summary
            assert summary["reports"] == 1, summary
            assert summary["npt"]["promoted"] == 0, summary
            assert summary["npt_by_category"][0]["hours"] == pytest.approx(28.75), summary
        with database.session() as session, pytest.raises(IntegrityError):
            session.execute(
                sqltable(
                    "npt_record",
                    column("id"),
                    column("well_id"),
                    column("category"),
                    column("duration_hours"),
                )
                .insert()
                .values(id=new_id("npt"), well_id="whatever", category="other", duration_hours=-1.0)
            )
    finally:
        database.dispose()
