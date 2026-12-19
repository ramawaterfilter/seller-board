"""WP-03 sync scheduler index: latest job per connector (ing.due_sync_connectors, job list);
additive."""

from pathlib import Path

from alembic import op

revision = "0036_sync_job_index"
down_revision = "0035_report_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: the index stays (re-upgrade is idempotent).
    pass
