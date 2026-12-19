"""Create accounts, login sessions and solo games."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the account, session, and solo game tables and indexes."""
    op.create_table(
        "account",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("username", sa.String(32), unique=True),
        sa.Column("display_name", sa.String(60), nullable=False),
        sa.Column("password_hash", sa.String(255)),
        sa.Column("oidc_identity", sa.String(64), unique=True),
    )
    op.create_table(
        "loginsession",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(32), sa.ForeignKey("account.id"), nullable=False),
        sa.Column("expires_at", sa.Integer, nullable=False),
    )
    op.create_index("ix_loginsession_account_id", "loginsession", ["account_id"])
    op.create_index("ix_loginsession_expires_at", "loginsession", ["expires_at"])
    op.create_table(
        "sologame",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("account_id", sa.String(32), sa.ForeignKey("account.id"), nullable=False),
        sa.Column("section", sa.String(32), nullable=False),
        sa.Column("ruleset", sa.String(32), nullable=False),
        sa.Column("targets", sa.JSON, nullable=False),
        sa.Column("results", sa.JSON, nullable=False),
    )
    op.create_index("ix_sologame_account_id", "sologame", ["account_id"])


def downgrade() -> None:
    """Drop the solo game, session, and account tables in dependency order."""
    op.drop_table("sologame")
    op.drop_table("loginsession")
    op.drop_table("account")
