"""Store resumable multiplayer quote rooms and their submissions."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create quote rooms and their account-owned roster entries."""
    op.create_table(
        "quoteroom",
        sa.Column("code", sa.String(8), primary_key=True),
        sa.Column(
            "host_id",
            sa.String(32),
            sa.ForeignKey("account.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.Integer, nullable=False),
        sa.Column("phase", sa.String(8), nullable=False),
        sa.Column("ruleset", sa.String(32), nullable=False),
        sa.Column("quote", sa.String(500)),
        sa.Column("candidates", sa.JSON, nullable=False),
    )
    op.create_index("ix_quoteroom_host_id", "quoteroom", ["host_id"])
    op.create_table(
        "quoteplayer",
        sa.Column(
            "room_code",
            sa.String(8),
            sa.ForeignKey("quoteroom.code", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "account_id",
            sa.String(32),
            sa.ForeignKey("account.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("eligible", sa.Boolean, nullable=False),
        sa.Column("submitted", sa.Boolean, nullable=False),
        sa.Column("guess", sa.String(80)),
        sa.Column("total", sa.Integer),
        sa.Column("reason", sa.String(60)),
        sa.Column("distance", sa.Integer),
    )
    op.create_index("ix_quoteplayer_account_id", "quoteplayer", ["account_id"])


def downgrade() -> None:
    """Drop quote submissions before dropping their rooms."""
    op.drop_table("quoteplayer")
    op.drop_table("quoteroom")
