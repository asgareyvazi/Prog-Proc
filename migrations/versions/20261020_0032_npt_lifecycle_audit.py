"""Constrain and audit explicit NPT lifecycle transitions.

Revision ID: 0032
Revises: 0031
Create Date: 2026-10-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


_ALLOWED = "'OPEN', 'CLOSED', 'UNKNOWN'"


def upgrade() -> None:
    op.add_column(
        "npt_record", sa.Column("lifecycle_event_id", sa.String(length=36), nullable=True)
    )

    op.create_table(
        "npt_lifecycle_event",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "npt_record_id",
            sa.String(length=36),
            sa.ForeignKey("npt_record.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_status", sa.String(length=16), nullable=False),
        sa.Column("to_status", sa.String(length=16), nullable=False),
        sa.Column("actor", sa.String(length=200), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            f"from_status IN ({_ALLOWED})", name="ck_npt_lifecycle_event_from_status"
        ),
        sa.CheckConstraint(f"to_status IN ({_ALLOWED})", name="ck_npt_lifecycle_event_to_status"),
    )
    op.create_index(
        "ix_npt_lifecycle_event_record",
        "npt_lifecycle_event",
        ["npt_record_id", "created_at"],
    )
    op.execute(
        "CREATE TRIGGER trg_npt_lifecycle_event_insert_guard BEFORE INSERT ON npt_lifecycle_event "
        "WHEN trim(NEW.actor) = '' OR trim(NEW.reason) = '' OR NOT EXISTS ("
        "SELECT 1 FROM npt_record r WHERE r.id = NEW.npt_record_id "
        "AND r.lifecycle_status = NEW.from_status) OR NOT ("
        "(NEW.from_status = 'UNKNOWN' AND NEW.to_status IN ('OPEN', 'CLOSED')) OR "
        "(NEW.from_status = 'OPEN' AND NEW.to_status = 'CLOSED') OR "
        "(NEW.from_status = 'CLOSED' AND NEW.to_status = 'OPEN')) BEGIN "
        "SELECT RAISE(ABORT, 'invalid NPT lifecycle transition event'); END"
    )
    op.execute(
        "CREATE TRIGGER trg_npt_lifecycle_status_insert "
        "BEFORE INSERT ON npt_record "
        "WHEN NEW.lifecycle_status NOT IN ('OPEN', 'CLOSED', 'UNKNOWN') BEGIN "
        "SELECT RAISE(ABORT, 'invalid NPT lifecycle state'); END"
    )
    op.execute(
        "CREATE TRIGGER trg_npt_lifecycle_status_update "
        "BEFORE UPDATE OF lifecycle_status ON npt_record "
        "WHEN NEW.lifecycle_status NOT IN ('OPEN', 'CLOSED', 'UNKNOWN') BEGIN "
        "SELECT RAISE(ABORT, 'invalid NPT lifecycle state'); END"
    )
    op.execute(
        "CREATE TRIGGER trg_npt_lifecycle_audit_required "
        "BEFORE UPDATE OF lifecycle_status ON npt_record "
        "WHEN NEW.lifecycle_status != OLD.lifecycle_status "
        "AND NEW.lifecycle_status IN ('OPEN', 'CLOSED', 'UNKNOWN') BEGIN "
        "SELECT CASE WHEN NEW.lifecycle_event_id IS NULL OR "
        "NEW.lifecycle_event_id = OLD.lifecycle_event_id OR NOT EXISTS ("
        "SELECT 1 FROM npt_lifecycle_event e WHERE e.id = NEW.lifecycle_event_id "
        "AND e.npt_record_id = OLD.id AND e.from_status = OLD.lifecycle_status "
        "AND e.to_status = NEW.lifecycle_status AND julianday(e.created_at) >= julianday(OLD.updated_at)"
        ") THEN RAISE(ABORT, 'NPT lifecycle transition requires a matching audited event') END; END"
    )
    op.execute(
        "CREATE TRIGGER trg_npt_lifecycle_pointer_guard "
        "BEFORE UPDATE OF lifecycle_event_id ON npt_record "
        "WHEN NEW.lifecycle_status = OLD.lifecycle_status "
        "AND NEW.lifecycle_event_id IS NOT OLD.lifecycle_event_id BEGIN "
        "SELECT RAISE(ABORT, 'NPT lifecycle event pointer changes only with lifecycle status'); END"
    )
    op.execute(
        "CREATE TRIGGER trg_npt_lifecycle_event_no_update BEFORE UPDATE ON npt_lifecycle_event "
        "BEGIN SELECT RAISE(ABORT, 'npt_lifecycle_event is append-only: updates are forbidden'); END"
    )
    op.execute(
        "CREATE TRIGGER trg_npt_lifecycle_event_no_delete BEFORE DELETE ON npt_lifecycle_event "
        "BEGIN SELECT RAISE(ABORT, 'npt_lifecycle_event is append-only: deletes are forbidden'); END"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_npt_lifecycle_event_no_delete")
    op.execute("DROP TRIGGER IF EXISTS trg_npt_lifecycle_event_insert_guard")
    op.execute("DROP TRIGGER IF EXISTS trg_npt_lifecycle_status_update")
    op.execute("DROP TRIGGER IF EXISTS trg_npt_lifecycle_status_insert")
    op.execute("DROP TRIGGER IF EXISTS trg_npt_lifecycle_event_no_update")
    op.execute("DROP TRIGGER IF EXISTS trg_npt_lifecycle_pointer_guard")
    op.execute("DROP TRIGGER IF EXISTS trg_npt_lifecycle_audit_required")
    op.drop_index("ix_npt_lifecycle_event_record", table_name="npt_lifecycle_event")
    op.drop_table("npt_lifecycle_event")
    op.drop_column("npt_record", "lifecycle_event_id")
