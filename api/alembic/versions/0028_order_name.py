"""WP-12 CON-05 order name on ledger.order_header; additive."""

from pathlib import Path

from alembic import op

revision = "0028_order_name"
down_revision = "0027_cogs_feed_errors"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: the column stays (re-upgrade is idempotent).
    pass
