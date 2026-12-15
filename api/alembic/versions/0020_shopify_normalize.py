"""WP-12 / WP-35 Shopify normalisation state, sync cursor, webhook receipts, GDPR; additive."""

from pathlib import Path

from alembic import op

revision = "0020_shopify_normalize"
down_revision = "0019_b2b_receivables_export"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Webhook receipts and GDPR requests are evidence; the additive policy keeps them.
    pass
