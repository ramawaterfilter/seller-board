"""WP-31 / CC-002 PR 2: b2b.v_posted_sales_fact.base_currency (INR for GST entities, the document
currency for VAT_SELLER documents). Additive: the view only gains a trailing column, so the
downgrade keeps it (a view column cannot be removed without DROP)."""

from pathlib import Path

from alembic import op

revision = "0041_b2b_base_currency"
down_revision = "0040_b2b_vat_seller"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    return  # additive policy: the extra view column stays; re-upgrade is idempotent
