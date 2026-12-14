"""WP-35 CON-32 courier / 3PL actual charges (files), tracking numbers; additive."""

from pathlib import Path

from alembic import op

revision = "0013_courier_actuals"
down_revision = "0012_order_rules_returns"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Imported files and charges are evidence; the additive policy keeps them.
    pass
