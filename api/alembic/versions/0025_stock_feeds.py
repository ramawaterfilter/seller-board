"""WP-15 warehouses, location mapping and scheduled stock feeds; additive."""

from pathlib import Path

from alembic import op

revision = "0025_stock_feeds"
down_revision = "0024_sync_worker"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: tables, columns and functions stay (re-upgrade is idempotent).
    pass
