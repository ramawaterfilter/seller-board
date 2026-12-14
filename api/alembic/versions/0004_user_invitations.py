"""WP-03 invitation storage; additive, data preserving."""

from pathlib import Path

from alembic import op

revision = "0004_user_invitations"
down_revision = "0003_shopify_connections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Invitation evidence and accepted grants stay under the additive migration policy.
    pass
