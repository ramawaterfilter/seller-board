"""WP-16 / WP-17 Money Back candidates, claims and credits; alert rules and alerts; additive."""

from pathlib import Path

from alembic import op

revision = "0016_moneyback_alerts"
down_revision = "0015_inventory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Claims, credits and alerts are evidence; the additive policy keeps them.
    pass
