"""Record when a solo game starts and finishes."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Games from before this change keep no dates. Nothing recorded when they were played.
    op.add_column("sologame", sa.Column("started_at", sa.Integer))
    op.add_column("sologame", sa.Column("completed_at", sa.Integer))


def downgrade() -> None:
    op.drop_column("sologame", "completed_at")
    op.drop_column("sologame", "started_at")
