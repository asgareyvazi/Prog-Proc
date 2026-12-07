"""SQLite migration boundary and downgrade contract for engineering design persistence."""

from __future__ import annotations

from sqlalchemy import create_engine, inspect

from drilling_intelligence.database.migrations import current_revision, heads, schema_diff, upgrade


def test_0033_upgrade_schema_parity_and_downgrade_are_reversible(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'engineering-0033.db'}")
    expected_tables = {
        "mud_program_revision",
        "mud_program_property",
        "mud_rheology_test",
        "mud_rheology_reading",
        "hydraulic_case",
        "hydraulic_case_segment",
    }
    try:
        baseline = upgrade(engine, "0032")
        assert baseline.current == "0032"
        before = set(inspect(engine).get_table_names())
        assert not expected_tables & before

        migrated = upgrade(engine, "head")
        assert migrated.current == "0033" and current_revision(engine) == "0033"
        assert heads() == ["0033"]
        assert expected_tables <= set(inspect(engine).get_table_names())
        assert schema_diff(engine) == {
            "missing_tables": [],
            "extra_tables": [],
            "missing_columns": [],
            "extra_columns": [],
        }

        down = upgrade(engine, "0032", allow_downgrade=True)
        assert down.mode == "downgraded" and current_revision(engine) == "0032"
        after = set(inspect(engine).get_table_names())
        assert not expected_tables & after
        assert before <= after

        again = upgrade(engine, "head")
        assert again.current == "0033" and current_revision(engine) == "0033"
        assert expected_tables <= set(inspect(engine).get_table_names())
        assert schema_diff(engine) == {
            "missing_tables": [],
            "extra_tables": [],
            "missing_columns": [],
            "extra_columns": [],
        }
    finally:
        engine.dispose()
