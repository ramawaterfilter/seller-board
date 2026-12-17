"""WP-31 owner decisions 2026-12-17: discount reason above the list maximum (F-M01), price-list
import history (REQ-106) and TDS certificates per customer x quarter (F-M05); additive."""

from pathlib import Path

from alembic import op

revision = "0031_b2b_discount_tds"
down_revision = "0030_b2b_price_lists"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: the column and tables stay (re-upgrade is idempotent).
    pass
