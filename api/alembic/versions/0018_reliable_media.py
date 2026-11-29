"""R3 durable claims, source byte provenance and storage deletion intents."""

from alembic import op
import sqlalchemy as sa

revision = "0018_reliable_media"
down_revision = "0017_trip_memories"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("media_assets", "image_generation_jobs"):
        op.add_column(table, sa.Column("work_token", sa.Uuid(), nullable=True))
        op.add_column(
            table, sa.Column("work_expires_at", sa.DateTime(timezone=True), nullable=True)
        )
        op.add_column(
            table, sa.Column("work_attempts", sa.Integer(), nullable=False, server_default="0")
        )
        op.add_column(
            table,
            sa.Column("deletion_pending", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    for name, kind in [
        ("upload_storage_key", sa.String(512)),
        ("source_byte_size", sa.BigInteger()),
        ("source_sha256", sa.String(64)),
        ("content_sha256", sa.String(64)),
    ]:
        op.add_column("media_assets", sa.Column(name, kind, nullable=True))
    op.add_column(
        "media_assets",
        sa.Column(
            "retention_policy", sa.String(32), nullable=False, server_default="legacy_processed"
        ),
    )
    op.add_column(
        "media_assets",
        sa.Column(
            "original_cleanup_status",
            sa.String(24),
            nullable=False,
            server_default="not_applicable",
        ),
    )
    op.add_column(
        "image_generation_jobs",
        sa.Column("submission_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "image_generation_jobs",
        sa.Column("source_snapshot", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.add_column("image_generation_jobs", sa.Column("output_sha256", sa.String(64), nullable=True))
    op.create_table(
        "object_cleanups",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("client_request_id", sa.Uuid(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("work_token", sa.Uuid(), nullable=True),
        sa.Column("work_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("work_attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("kind", "target_id", name="uq_cleanup_kind_target"),
    )
    op.create_index("ix_object_cleanups_user_id", "object_cleanups", ["user_id"])
    op.create_index("ix_object_cleanups_target_id", "object_cleanups", ["target_id"])
    op.create_index("ix_object_cleanups_status", "object_cleanups", ["status"])


def downgrade():
    raise RuntimeError(
        "R3 contains private provenance/deletion intents; restore a verified backup instead of dropping them."
    )
