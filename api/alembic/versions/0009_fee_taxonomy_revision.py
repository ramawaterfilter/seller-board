"""WP-07 fee taxonomy revision + allowed P&L lines for classification (SCR-032); additive."""

from pathlib import Path

from alembic import op

revision = "0009_fee_taxonomy_revision"
down_revision = "0008_store_tax_basis"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Classification evidence stays under the additive migration policy.
    pass
