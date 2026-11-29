"""Associate confirmed agent plans with versioned formal trips."""

import sqlalchemy as sa

from alembic import op

revision = "0016_trip_workflow"
down_revision = "0015_merge_itinerary_agent"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("trips") as batch:
        batch.add_column(sa.Column("revision", sa.Integer(), server_default="1", nullable=False))
        batch.add_column(sa.Column("source_run_id", sa.Uuid(), nullable=True))
        batch.add_column(
            sa.Column(
                "verification_status", sa.String(32), server_default="unverified", nullable=False
            )
        )
        batch.create_foreign_key(
            "fk_trip_source_run", "agent_runs", ["source_run_id"], ["id"], ondelete="SET NULL"
        )
        batch.create_index("ix_trips_source_run_id", ["source_run_id"])
    op.create_table(
        "trip_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "trip_id", sa.Uuid(), sa.ForeignKey("trips.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column(
            "run_id", sa.Uuid(), sa.ForeignKey("agent_runs.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "artifact_id",
            sa.Uuid(),
            sa.ForeignKey("agent_artifacts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("trip_id", "revision", name="uq_trip_version_revision"),
        sa.UniqueConstraint("run_id", name="uq_trip_version_run"),
    )
    op.create_index("ix_trip_versions_trip_id", "trip_versions", ["trip_id"])


def downgrade() -> None:
    # This deliberately does not delete trips. Back up R1 version data before downgrading.
    op.drop_table("trip_versions")
    with op.batch_alter_table("trips") as batch:
        batch.drop_index("ix_trips_source_run_id")
        batch.drop_constraint("fk_trip_source_run", type_="foreignkey")
        batch.drop_column("verification_status")
        batch.drop_column("source_run_id")
        batch.drop_column("revision")
