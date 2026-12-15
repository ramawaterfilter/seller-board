"""WP-10 indirect expenses and variable expense rules (cost.expense); additive."""

from pathlib import Path

from alembic import op

revision = "0010_expenses"
down_revision = "0009_fee_taxonomy_revision"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Expense records are evidence; the additive migration policy keeps them.
    pass
