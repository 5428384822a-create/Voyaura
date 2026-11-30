"""Block incomplete restored instances before private data access or resume."""
import sqlalchemy as sa
from alembic import op

revision="0021_restore_completion"
down_revision="0020_maintenance"
branch_labels=None
depends_on=None


def upgrade():
    op.add_column("restore_binding",sa.Column("status",sa.String(16),nullable=False,server_default="verified"))


def downgrade():
    raise RuntimeError("Restore guards must not be removed from active data; use a verified backup and release.")
