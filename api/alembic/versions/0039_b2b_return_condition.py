"""WP-31 / CALC-096: return_condition on b2b.v_posted_sales_fact (sellable B2B returns restore
COGS in the profit book); additive."""

from pathlib import Path

from alembic import op

revision = "0039_b2b_return_condition"
down_revision = "0038_marketplace_uploads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: the extra view column stays (re-upgrade is idempotent).
    pass
