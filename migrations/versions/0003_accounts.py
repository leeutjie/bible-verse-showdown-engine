"""Add account permissions, blocking, and moderation history."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "account", sa.Column("is_admin", sa.Boolean, nullable=False, server_default=sa.false())
    )
    op.add_column(
        "account", sa.Column("blocked", sa.Boolean, nullable=False, server_default=sa.false())
    )
    op.create_table(
        "moderationevent",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("actor_id", sa.String(32), sa.ForeignKey("account.id", ondelete="SET NULL")),
        sa.Column("target_id", sa.String(32), sa.ForeignKey("account.id", ondelete="SET NULL")),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("occurred_at", sa.Integer, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("moderationevent")
    op.drop_column("account", "blocked")
    op.drop_column("account", "is_admin")
