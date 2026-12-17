"""WP-09 variant merge: cost.variant_merge and cost.effective_variant(); additive."""

from pathlib import Path

from alembic import op

revision = "0034_variant_merge"
down_revision = "0033_manual_ad_spend"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: the table and function stay (re-upgrade is idempotent).
    pass
