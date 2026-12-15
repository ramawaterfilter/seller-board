"""WP-31 slice 31a tax masters and B2B documents (posted documents immutable); additive."""

from pathlib import Path

from alembic import op

revision = "0018_b2b_tax"
down_revision = "0017_reporting"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Posted B2B documents are legal records; the additive policy keeps them.
    pass
