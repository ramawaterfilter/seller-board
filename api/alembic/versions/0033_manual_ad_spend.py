"""WP-37 manual ad spend: name, store and manual flag on ads.ad_account; additive."""

from pathlib import Path

from alembic import op

revision = "0033_manual_ad_spend"
down_revision = "0032_period_close_store"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: the columns and index stay (re-upgrade is idempotent).
    pass
