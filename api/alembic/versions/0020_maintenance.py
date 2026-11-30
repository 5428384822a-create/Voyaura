"""Quiescent maintenance and fenced API write admission."""

import sqlalchemy as sa
from alembic import op

revision = "0020_maintenance"
down_revision = "0019_worker_status"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "maintenance_control",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute(
        sa.text(
            "INSERT INTO maintenance_control (id, mode, revision, changed_at) VALUES (1, 'running', 0, CURRENT_TIMESTAMP)"
        )
    )
    op.create_table(
        "api_write_leases",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_api_write_leases_expires_at", "api_write_leases", ["expires_at"])
    op.create_table(
        "restore_binding",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bucket", sa.String(128), nullable=False),
        sa.Column("endpoint", sa.String(300), nullable=False),
        sa.Column("provider_root", sa.String(1000), nullable=True),
        sa.Column("backup_id", sa.String(64), nullable=False),
    )


def downgrade():
    op.drop_table("restore_binding")
    op.drop_table("api_write_leases")
    op.drop_table("maintenance_control")
