"""Add an independent NPT event lifecycle dimension.

Revision ID: 0031
Revises: 0030
Create Date: 2026-10-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Confirmation is not lifecycle. Existing event openness cannot be inferred from a
    # duration, candidate state, timestamp, or cause; legacy rows therefore remain UNKNOWN.
    op.add_column(
        "npt_record",
        sa.Column(
            "lifecycle_status", sa.String(length=16), nullable=False, server_default="UNKNOWN"
        ),
    )
    op.create_index("ix_npt_lifecycle", "npt_record", ["well_id", "lifecycle_status"])


def downgrade() -> None:
    op.drop_index("ix_npt_lifecycle", table_name="npt_record")
    op.drop_column("npt_record", "lifecycle_status")
