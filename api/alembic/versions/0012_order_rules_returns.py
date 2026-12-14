"""WP-35 order inclusion rules, RTO handling, return cost profiles and order tags; additive."""

from pathlib import Path

from alembic import op

revision = "0012_order_rules_returns"
down_revision = "0011_fulfilment_fee_profiles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Rules and profiles are configuration evidence; the additive policy keeps them.
    pass
