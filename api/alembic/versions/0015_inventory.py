"""WP-15 inventory: warehouses, stock snapshots, movements, suppliers, settings, POs; additive."""

from pathlib import Path

from alembic import op

revision = "0015_inventory"
down_revision = "0014_customer_replenishment"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Stock evidence and purchase records are kept; the additive policy forbids drops.
    pass
