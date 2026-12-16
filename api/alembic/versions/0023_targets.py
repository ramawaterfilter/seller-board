"""WP-36 targets & budget vs actual (F-B15, REQ-082, CALC-107, SCR-131); additive."""

from pathlib import Path

from alembic import op

revision = "0023_targets"
down_revision = "0022_parallel_run"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Targets and version locks are finance records; the additive policy keeps them.
    pass
