"""WP-03 raw "latest version per object" index (normalize, location lists, data-quality bar);
additive."""

from pathlib import Path

from alembic import op

revision = "0037_raw_latest_index"
down_revision = "0036_sync_job_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: the index stays (re-upgrade is idempotent).
    pass
