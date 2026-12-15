"""WP-14 customers schema: replenishment cycles per product (CALC-106); additive."""

from pathlib import Path

from alembic import op

revision = "0014_customer_replenishment"
down_revision = "0013_courier_actuals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Cycle settings are configuration evidence; the additive policy keeps them.
    pass
