"""Store verse limits and active hint progress."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add clue limits and hint progress to the solo game table."""
    op.add_column(
        "sologame", sa.Column("verse_limit", sa.Integer, nullable=False, server_default="1")
    )
    op.add_column(
        "sologame", sa.Column("hint_step", sa.Integer, nullable=False, server_default="0")
    )


def downgrade() -> None:
    """Remove clue limits and hint progress from the solo game table."""
    op.drop_column("sologame", "hint_step")
    op.drop_column("sologame", "verse_limit")
