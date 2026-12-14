"""WP-04 legal entity/brand directories, store links, fiscal year start; additive."""

from pathlib import Path

from alembic import op

revision = "0006_entity_directory"
down_revision = "0005_workspace_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    # Directory evidence and store links stay under the additive migration policy.
    pass
