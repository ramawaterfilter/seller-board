"""WP-34 parallel run vs Sellerboard exports (F-B16, REQ-083); additive."""

from pathlib import Path

from alembic import op

revision = "0022_parallel_run"
down_revision = "0021_cogs_completion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Runs, imports and results are evidence; the additive policy keeps them.
    pass
