"""WP-07 per-store period close, restatement deltas and closed-month settings guards; additive."""

from pathlib import Path

from alembic import op

revision = "0032_period_close_store"
down_revision = "0031_b2b_discount_tds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: the table, functions and triggers stay (re-upgrade is idempotent).
    pass
