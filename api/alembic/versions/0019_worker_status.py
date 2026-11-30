"""R4 service heartbeat; planner evidence stays in immutable JSON snapshots."""
import sqlalchemy as sa
from alembic import op

revision = "0019_worker_status"
down_revision = "0018_reliable_media"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("worker_heartbeats",
        sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False), sa.Column("current_job_id", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table("worker_heartbeats")
