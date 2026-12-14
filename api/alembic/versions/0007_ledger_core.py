"""WP-06/WP-07/WP-37 ledger core: channel, FX rates, products/COGS, ledger, ad spend; additive."""

from pathlib import Path

from alembic import op

revision = "0007_ledger_core"
down_revision = "0006_entity_directory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Ledger, cost and FX rows are evidence; the additive migration policy keeps them.
    pass
