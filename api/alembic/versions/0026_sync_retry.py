"""WP-12 sync retries with backoff, then dead + SYNC_DEAD (spec §5.3 / §7.1); additive."""

from pathlib import Path

from alembic import op

revision = "0026_sync_retry"
down_revision = "0025_stock_feeds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: columns and the function stay (re-upgrade is idempotent).
    pass
