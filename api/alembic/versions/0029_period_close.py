"""WP-07 period close: ws.period, posting function, recorded_at, cost-batch guard; additive."""

from pathlib import Path

from alembic import op

revision = "0029_period_close"
down_revision = "0028_order_name"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: table, columns, functions and trigger stay (re-upgrade is idempotent).
    pass
