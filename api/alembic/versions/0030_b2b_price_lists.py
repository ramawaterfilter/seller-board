"""WP-31 B2B price lists (F-M01), TDS certificates (F-M05) and B2B region by place of supply
(CALC-111); additive."""

from pathlib import Path

from alembic import op

revision = "0030_b2b_price_lists"
down_revision = "0029_period_close"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: tables, columns and the view column stay (re-upgrade is idempotent).
    pass
