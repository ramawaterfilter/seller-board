"""WP-04 workspace settings columns and store directory; additive, data preserving."""

from pathlib import Path

from alembic import op

revision = "0005_workspace_settings"
down_revision = "0004_user_invitations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Store directory evidence and workspace settings stay under the additive migration policy.
    pass
