"""WP-13/WP-35 shipping + pick & pack profiles, payment-fee rules, shipping policy; additive."""

from pathlib import Path

from alembic import op

revision = "0011_fulfilment_fee_profiles"
down_revision = "0010_expenses"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Profiles and rules are configuration evidence; the additive policy keeps them.
    pass
