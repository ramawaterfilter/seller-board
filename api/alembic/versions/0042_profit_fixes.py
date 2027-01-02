"""Issue hunt 2027-01-02 (WP-08 / WP-31 / WP-13): b2b.v_posted_sales_fact leaves out drafts that
were cancelled before posting (P1); ledger.order_header.payment_gateway and
cost.payment_fee_rule.gateway for gateway-specific fee rules (P6). Additive: columns stay on
downgrade; the view is re-created from 0041 so the predicate change is reversible."""

from pathlib import Path

from alembic import op

revision = "0042_profit_fixes"
down_revision = "0041_b2b_base_currency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # additive policy: the new columns stay; the view goes back to the 0041 predicate
    op.execute(Path(__file__).with_name("0041_b2b_base_currency.sql").read_text(encoding="utf-8"))
