"""WP-09 cost feed row errors on cost.cogs_feed (F-C07, REQ-027); additive."""

from pathlib import Path

from alembic import op

revision = "0027_cogs_feed_errors"
down_revision = "0026_sync_retry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: the column stays (re-upgrade is idempotent).
    pass
