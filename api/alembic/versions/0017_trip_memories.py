"""R2 stable places, actual record precision and versioned trip stories (additive)."""

from alembic import op
import sqlalchemy as sa

revision = "0017_trip_memories"
down_revision = "0016_trip_workflow"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memory_places",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "city_id", sa.Uuid(), sa.ForeignKey("cities.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("identity_key", sa.String(64), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "identity_key", name="uq_memory_place_identity"),
    )
    with op.batch_alter_table("city_memories") as batch:
        batch.add_column(sa.Column("trip_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("place_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("occurred_on", sa.Date(), nullable=True))
        batch.add_column(
            sa.Column(
                "time_precision", sa.String(24), nullable=False, server_default="legacy_datetime"
            )
        )
        batch.add_column(
            sa.Column(
                "record_timezone", sa.String(64), nullable=False, server_default="Asia/Shanghai"
            )
        )
        batch.add_column(
            sa.Column(
                "record_source", sa.String(24), nullable=False, server_default="user_recorded"
            )
        )
        batch.add_column(sa.Column("revision", sa.Integer(), nullable=False, server_default="1"))
        batch.add_column(sa.Column("trip_revision", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_memory_trip", "trips", ["trip_id"], ["id"], ondelete="RESTRICT"
        )
        batch.create_foreign_key(
            "fk_memory_place", "memory_places", ["place_id"], ["id"], ondelete="RESTRICT"
        )
        batch.create_index("ix_city_memories_trip_id", ["trip_id"])
        batch.create_index("ix_city_memories_place_id", ["place_id"])
    op.create_table(
        "trip_stories",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "trip_id", sa.Uuid(), sa.ForeignKey("trips.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column(
            "current_run_id",
            sa.Uuid(),
            sa.ForeignKey("agent_runs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_trip_stories_user_id", "trip_stories", ["user_id"])
    op.create_index("ix_trip_stories_trip_id", "trip_stories", ["trip_id"])
    op.create_table(
        "story_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "story_id",
            sa.Uuid(),
            sa.ForeignKey("trip_stories.id", ondelete="CASCADE"),
            nullable=False,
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
        sa.UniqueConstraint("story_id", "revision", name="uq_story_version_revision"),
        sa.UniqueConstraint("run_id", name="uq_story_version_run"),
    )
    op.create_index("ix_story_versions_story_id", "story_versions", ["story_id"])


def downgrade() -> None:
    # Never automatically destroy private R2 records or source links on rollback.
    raise RuntimeError("R2 downgrade is intentionally blocked. Restore a verified database backup.")
