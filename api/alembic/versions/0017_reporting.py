"""WP-11 / WP-25 report exports, schedules, cash entries and GL account map; additive."""

from pathlib import Path

from alembic import op

revision = "0017_reporting"
down_revision = "0016_moneyback_alerts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Exports, schedules and cash entries are records; the additive policy keeps them.
    pass
