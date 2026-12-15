"""WP-09 / WP-07 landed cost, bundles, cost import and feeds, refund settings; additive."""

from pathlib import Path

from alembic import op

revision = "0021_cogs_completion"
down_revision = "0020_shopify_normalize"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Cost elements, imports and feeds are evidence; the additive policy keeps them.
    pass
