"""WP-31 slice 31b receivables, export FX, stock deduction, commission, B2B P&L; additive."""

from pathlib import Path

from alembic import op

revision = "0019_b2b_receivables_export"
down_revision = "0018_b2b_tax"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Posted B2B documents are legal records; the additive policy keeps them.
    pass
