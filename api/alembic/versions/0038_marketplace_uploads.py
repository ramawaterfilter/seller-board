"""WP-23 marketplace uploads (SCR-138, F-J06, REQ-186): ing.upload_batch, ing.upload_record,
ing.settlement, ing.fee_coverage; additive."""

from pathlib import Path

from alembic import op

revision = "0038_marketplace_uploads"
down_revision = "0037_raw_latest_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Additive policy: the tables stay (re-upgrade is idempotent).
    pass
