"""Revisioned Mud Program, raw rheology tests, and saved hydraulics cases.

Revision ID: 0033
Revises: 0032
Create Date: 2026-10-20

SQLite is the tested local workspace runtime. The tables use portable SQLAlchemy
columns, but this migration deliberately fails closed on other dialects until their
trigger and transaction behavior has an explicit qualification matrix.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        raise RuntimeError("engineering design migration 0033 is SQLite-tested only")

    op.create_table(
        "mud_program_revision",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("series_id", sa.String(36), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "supersedes_id",
            sa.String(36),
            sa.ForeignKey("mud_program_revision.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "well_id", sa.String(36), sa.ForeignKey("well.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "section_id",
            sa.String(36),
            sa.ForeignKey("well_section.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("mud_system", sa.String(32), nullable=False),
        sa.Column("planned_md_top_m", sa.Float()),
        sa.Column("planned_md_bottom_m", sa.Float()),
        sa.Column("planned_start_text", sa.String(80)),
        sa.Column("planned_end_text", sa.String(80)),
        sa.Column("design_basis", sa.Text(), nullable=False, server_default=""),
        sa.Column("source_reference", sa.String(500), nullable=False, server_default=""),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("document.id", ondelete="SET NULL")),
        sa.Column(
            "document_version_id",
            sa.String(36),
            sa.ForeignKey("document_version.id", ondelete="SET NULL"),
        ),
        sa.Column("source_sha256", sa.String(64)),
        sa.Column("source_locator", sa.JSON()),
        sa.Column("source_excerpt", sa.Text()),
        sa.Column(
            "source_state", sa.String(40), nullable=False, server_default="UNVERIFIED_DECLARATION"
        ),
        sa.Column(
            "drilling_program_id",
            sa.String(36),
            sa.ForeignKey("drilling_program.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "drilling_program_section_id",
            sa.String(36),
            sa.ForeignKey("program_section.id", ondelete="SET NULL"),
        ),
        sa.Column("review_status", sa.String(32), nullable=False, server_default="DRAFT"),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column("reviewed_by", sa.String(200)),
        sa.Column("approved_by", sa.String(200)),
        sa.Column("review_note", sa.Text()),
        sa.Column("assumptions", sa.JSON()),
        sa.Column("provenance", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("revision > 0", name="ck_mud_program_revision_positive"),
        sa.CheckConstraint(
            "mud_system IN ('WATER_BASED','NON_AQUEOUS','OTHER','UNSPECIFIED')",
            name="ck_mud_program_system",
        ),
        sa.CheckConstraint(
            "review_status IN ('DRAFT','TECHNICALLY_REVIEWED','APPROVED','REVIEW_REQUIRED')",
            name="ck_mud_program_review_status",
        ),
        sa.CheckConstraint(
            "planned_md_top_m IS NULL OR planned_md_top_m >= 0",
            name="ck_mud_program_top_nonnegative",
        ),
        sa.CheckConstraint(
            "planned_md_bottom_m IS NULL OR planned_md_bottom_m >= 0",
            name="ck_mud_program_bottom_nonnegative",
        ),
        sa.CheckConstraint(
            "planned_md_top_m IS NULL OR planned_md_bottom_m IS NULL OR planned_md_bottom_m > planned_md_top_m",
            name="ck_mud_program_interval_order",
        ),
        sa.UniqueConstraint("series_id", "revision", name="uq_mud_program_series_revision"),
    )
    op.create_index(
        "uq_mud_program_one_current",
        "mud_program_revision",
        ["series_id"],
        unique=True,
        sqlite_where=sa.text("is_current = 1"),
    )
    op.create_index(
        "uq_mud_program_one_child",
        "mud_program_revision",
        ["supersedes_id"],
        unique=True,
        sqlite_where=sa.text("supersedes_id IS NOT NULL"),
    )
    op.create_index(
        "ix_mud_program_scope", "mud_program_revision", ["well_id", "section_id", "is_current"]
    )

    op.create_table(
        "mud_program_property",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "program_revision_id",
            sa.String(36),
            sa.ForeignKey("mud_program_revision.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("property_key", sa.String(64), nullable=False),
        sa.Column("minimum_value", sa.Float()),
        sa.Column("target_value", sa.Float()),
        sa.Column("maximum_value", sa.Float()),
        sa.Column("unit", sa.String(32), nullable=False),
        sa.Column("source_reference", sa.String(500), nullable=False, server_default=""),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("document.id", ondelete="SET NULL")),
        sa.Column(
            "document_version_id",
            sa.String(36),
            sa.ForeignKey("document_version.id", ondelete="SET NULL"),
        ),
        sa.Column("source_sha256", sa.String(64)),
        sa.Column("source_locator", sa.JSON()),
        sa.Column("source_excerpt", sa.Text()),
        sa.Column(
            "source_state", sa.String(40), nullable=False, server_default="UNVERIFIED_DECLARATION"
        ),
        sa.Column("review_status", sa.String(32), nullable=False, server_default="UNREVIEWED"),
        sa.Column("reviewed_by", sa.String(200)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "minimum_value IS NULL OR target_value IS NULL OR minimum_value <= target_value",
            name="ck_mud_property_min_target",
        ),
        sa.CheckConstraint(
            "target_value IS NULL OR maximum_value IS NULL OR target_value <= maximum_value",
            name="ck_mud_property_target_max",
        ),
        sa.CheckConstraint(
            "minimum_value IS NOT NULL OR target_value IS NOT NULL OR maximum_value IS NOT NULL",
            name="ck_mud_property_has_value",
        ),
        sa.UniqueConstraint(
            "program_revision_id", "property_key", name="uq_mud_program_property_key"
        ),
    )
    op.create_index(
        "ix_mud_program_property_revision", "mud_program_property", ["program_revision_id"]
    )

    op.create_table(
        "mud_rheology_test",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "well_id", sa.String(36), sa.ForeignKey("well.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "section_id",
            sa.String(36),
            sa.ForeignKey("well_section.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "mud_program_revision_id",
            sa.String(36),
            sa.ForeignKey("mud_program_revision.id", ondelete="SET NULL"),
        ),
        sa.Column("sample_id", sa.String(160), nullable=False),
        sa.Column("sample_kind", sa.String(16), nullable=False),
        sa.Column("measured_at", sa.DateTime(timezone=True)),
        sa.Column("measured_md_m", sa.Float()),
        sa.Column("instrument_model", sa.String(200), nullable=False),
        sa.Column("instrument_geometry", sa.String(32), nullable=False),
        sa.Column("conversion_basis", sa.String(64), nullable=False, server_default=""),
        sa.Column("calibration_reference", sa.String(300), nullable=False, server_default=""),
        sa.Column("temperature_value", sa.Float()),
        sa.Column("temperature_unit", sa.String(8), nullable=False, server_default=""),
        sa.Column("source_reference", sa.String(500), nullable=False, server_default=""),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("document.id", ondelete="SET NULL")),
        sa.Column(
            "document_version_id",
            sa.String(36),
            sa.ForeignKey("document_version.id", ondelete="SET NULL"),
        ),
        sa.Column("source_sha256", sa.String(64)),
        sa.Column("source_locator", sa.JSON()),
        sa.Column("source_excerpt", sa.Text()),
        sa.Column(
            "source_state", sa.String(40), nullable=False, server_default="UNVERIFIED_DECLARATION"
        ),
        sa.Column("review_status", sa.String(32), nullable=False, server_default="UNREVIEWED"),
        sa.Column("reviewed_by", sa.String(200)),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column(
            "supersedes_id",
            sa.String(36),
            sa.ForeignKey("mud_rheology_test.id", ondelete="SET NULL"),
        ),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("provenance", sa.JSON()),
        sa.Column("attributes", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("sample_kind IN ('FIELD','LAB')", name="ck_mud_rheology_sample_kind"),
        sa.CheckConstraint(
            "instrument_geometry IN ('FANN_R1_B1','DECLARED_OTHER')",
            name="ck_mud_rheology_geometry",
        ),
        sa.CheckConstraint(
            "temperature_unit IN ('','degC','degF')", name="ck_mud_rheology_temperature_unit"
        ),
        sa.CheckConstraint(
            "review_status IN ('UNREVIEWED','VALUE_ACCEPTED','REVIEW_REQUIRED')",
            name="ck_mud_rheology_review_status",
        ),
    )
    op.create_index(
        "ix_mud_rheology_scope", "mud_rheology_test", ["well_id", "section_id", "measured_at"]
    )
    op.create_index(
        "uq_mud_rheology_one_correction",
        "mud_rheology_test",
        ["supersedes_id"],
        unique=True,
        sqlite_where=sa.text("supersedes_id IS NOT NULL"),
    )
    op.create_index("ix_mud_rheology_program", "mud_rheology_test", ["mud_program_revision_id"])

    op.create_table(
        "mud_rheology_reading",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "test_id",
            sa.String(36),
            sa.ForeignKey("mud_rheology_test.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rpm", sa.Integer(), nullable=False),
        sa.Column("dial_reading", sa.Float(), nullable=False),
        sa.Column("raw_text", sa.String(120)),
        sa.Column("unit", sa.String(32), nullable=False, server_default="dial unit"),
        sa.CheckConstraint("rpm > 0", name="ck_mud_rheology_rpm_positive"),
        sa.CheckConstraint("dial_reading >= 0", name="ck_mud_rheology_reading_nonnegative"),
        sa.UniqueConstraint("test_id", "rpm", name="uq_mud_rheology_reading_rpm"),
    )
    op.create_index("ix_mud_rheology_reading_test", "mud_rheology_reading", ["test_id", "rpm"])

    op.create_table(
        "hydraulic_case",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("series_id", sa.String(36), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "supersedes_id", sa.String(36), sa.ForeignKey("hydraulic_case.id", ondelete="SET NULL")
        ),
        sa.Column(
            "well_id", sa.String(36), sa.ForeignKey("well.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "section_id",
            sa.String(36),
            sa.ForeignKey("well_section.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column(
            "mud_program_revision_id",
            sa.String(36),
            sa.ForeignKey("mud_program_revision.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "rheology_test_id",
            sa.String(36),
            sa.ForeignKey("mud_rheology_test.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "rheology_calculation_id",
            sa.String(36),
            sa.ForeignKey("calculation.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "calculation_id", sa.String(36), sa.ForeignKey("calculation.id", ondelete="SET NULL")
        ),
        sa.Column(
            "bha_report_id", sa.String(36), sa.ForeignKey("bha_report.id", ondelete="SET NULL")
        ),
        sa.Column(
            "bit_record_id", sa.String(36), sa.ForeignKey("bit_record.id", ondelete="SET NULL")
        ),
        sa.Column("flow_rate_m3_s", sa.Float(), nullable=False),
        sa.Column("mud_density_kg_m3", sa.Float(), nullable=False),
        sa.Column("rheology_model", sa.String(32), nullable=False),
        sa.Column("dynamic_viscosity_pa_s", sa.Float()),
        sa.Column("plastic_viscosity_pa_s", sa.Float()),
        sa.Column("yield_stress_pa", sa.Float()),
        sa.Column("consistency_pa_s_n", sa.Float()),
        sa.Column("flow_behavior_index", sa.Float()),
        sa.Column("temperature_value", sa.Float()),
        sa.Column("temperature_unit", sa.String(8), nullable=False, server_default=""),
        sa.Column("bit_nozzles_mm", sa.JSON()),
        sa.Column("nozzle_discharge_coefficient", sa.Float()),
        sa.Column("tvd_bottom_m", sa.Float(), nullable=False),
        sa.Column("pump_max_pressure_pa", sa.Float()),
        sa.Column("pump_max_flow_m3_s", sa.Float()),
        sa.Column("surface_pressure_loss_pa", sa.Float()),
        sa.Column("source_reference", sa.String(500), nullable=False, server_default=""),
        sa.Column(
            "source_state", sa.String(40), nullable=False, server_default="UNVERIFIED_DECLARATION"
        ),
        sa.Column("review_status", sa.String(32), nullable=False, server_default="DRAFT"),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column("reviewed_by", sa.String(200)),
        sa.Column("assumptions", sa.JSON()),
        sa.Column("warnings", sa.JSON()),
        sa.Column("outputs", sa.JSON()),
        sa.Column("execution_status", sa.String(32), nullable=False, server_default="NOT_RUN"),
        sa.Column(
            "qualification_status", sa.String(32), nullable=False, server_default="NOT_QUALIFIED"
        ),
        sa.Column("attributes", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("revision > 0", name="ck_hydraulic_case_revision_positive"),
        sa.CheckConstraint("flow_rate_m3_s > 0", name="ck_hydraulic_flow_positive"),
        sa.CheckConstraint("mud_density_kg_m3 > 0", name="ck_hydraulic_density_positive"),
        sa.CheckConstraint(
            "rheology_model IN ('NEWTONIAN','BINGHAM_PLASTIC')", name="ck_hydraulic_rheology_model"
        ),
        sa.CheckConstraint("tvd_bottom_m > 0", name="ck_hydraulic_tvd_positive"),
        sa.CheckConstraint(
            "temperature_unit IN ('','degC','degF')", name="ck_hydraulic_temperature_unit"
        ),
        sa.CheckConstraint(
            "review_status IN ('DRAFT','TECHNICALLY_REVIEWED','APPROVED','REVIEW_REQUIRED')",
            name="ck_hydraulic_review_status",
        ),
        sa.UniqueConstraint("series_id", "revision", name="uq_hydraulic_case_series_revision"),
    )
    op.create_index(
        "uq_hydraulic_case_one_current",
        "hydraulic_case",
        ["series_id"],
        unique=True,
        sqlite_where=sa.text("is_current = 1"),
    )
    op.create_index(
        "uq_hydraulic_case_one_child",
        "hydraulic_case",
        ["supersedes_id"],
        unique=True,
        sqlite_where=sa.text("supersedes_id IS NOT NULL"),
    )
    op.create_index(
        "ix_hydraulic_case_scope", "hydraulic_case", ["well_id", "section_id", "is_current"]
    )

    op.create_table(
        "hydraulic_case_segment",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "hydraulic_case_id",
            sa.String(36),
            sa.ForeignKey("hydraulic_case.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("segment_kind", sa.String(16), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column(
            "bha_component_id",
            sa.String(36),
            sa.ForeignKey("bha_component.id", ondelete="SET NULL"),
        ),
        sa.Column("length_m", sa.Float(), nullable=False),
        sa.Column("md_top_m", sa.Float()),
        sa.Column("md_bottom_m", sa.Float()),
        sa.Column("tvd_bottom_m", sa.Float()),
        sa.Column("pipe_internal_diameter_m", sa.Float()),
        sa.Column("annulus_inner_diameter_m", sa.Float()),
        sa.Column("annulus_outer_diameter_m", sa.Float()),
        sa.Column("source_reference", sa.String(500), nullable=False, server_default=""),
        sa.Column("source_sha256", sa.String(64)),
        sa.Column("flow_area_m2", sa.Float()),
        sa.Column("average_velocity_m_s", sa.Float()),
        sa.Column("reynolds_number", sa.Float()),
        sa.Column("flow_regime", sa.String(32), nullable=False, server_default=""),
        sa.Column("friction_pressure_drop_pa", sa.Float()),
        sa.Column("method_id", sa.String(100), nullable=False, server_default=""),
        sa.CheckConstraint("sequence > 0", name="ck_hydraulic_segment_sequence_positive"),
        sa.CheckConstraint("segment_kind IN ('PIPE','ANNULUS')", name="ck_hydraulic_segment_kind"),
        sa.CheckConstraint("length_m > 0", name="ck_hydraulic_segment_length_positive"),
        sa.UniqueConstraint("hydraulic_case_id", "sequence", name="uq_hydraulic_segment_sequence"),
    )
    op.create_index(
        "ix_hydraulic_segment_case", "hydraulic_case_segment", ["hydraulic_case_id", "sequence"]
    )

    # Raw measurement and saved geometry/result rows cannot be edited in place. A correction or
    # design change is a new, linked revision, preserving reviewable history.
    for table, prefix in (
        ("mud_rheology_reading", "mud_rheology_reading"),
        ("mud_program_property", "mud_program_property"),
        ("hydraulic_case_segment", "hydraulic_case_segment"),
    ):
        op.execute(
            f"CREATE TRIGGER trg_{prefix}_no_update BEFORE UPDATE ON {table} BEGIN SELECT RAISE(ABORT, '{table} is an immutable snapshot'); END"
        )
        op.execute(
            f"CREATE TRIGGER trg_{prefix}_no_delete BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT, '{table} is an immutable snapshot'); END"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name != "sqlite":
        raise RuntimeError("engineering design migration 0033 is SQLite-tested only")
    for prefix in ("mud_rheology_reading", "mud_program_property", "hydraulic_case_segment"):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{prefix}_no_delete")
        op.execute(f"DROP TRIGGER IF EXISTS trg_{prefix}_no_update")
    op.drop_index("ix_hydraulic_segment_case", table_name="hydraulic_case_segment")
    op.drop_table("hydraulic_case_segment")
    op.drop_index("ix_hydraulic_case_scope", table_name="hydraulic_case")
    op.drop_index("uq_hydraulic_case_one_child", table_name="hydraulic_case")
    op.drop_index("uq_hydraulic_case_one_current", table_name="hydraulic_case")
    op.drop_table("hydraulic_case")
    op.drop_index("ix_mud_rheology_reading_test", table_name="mud_rheology_reading")
    op.drop_table("mud_rheology_reading")
    op.drop_index("ix_mud_rheology_program", table_name="mud_rheology_test")
    op.drop_index("uq_mud_rheology_one_correction", table_name="mud_rheology_test")
    op.drop_index("ix_mud_rheology_scope", table_name="mud_rheology_test")
    op.drop_table("mud_rheology_test")
    op.drop_index("ix_mud_program_property_revision", table_name="mud_program_property")
    op.drop_table("mud_program_property")
    op.drop_index("ix_mud_program_scope", table_name="mud_program_revision")
    op.drop_index("uq_mud_program_one_child", table_name="mud_program_revision")
    op.drop_index("uq_mud_program_one_current", table_name="mud_program_revision")
    op.drop_table("mud_program_revision")
