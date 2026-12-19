"""${message}"""
from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}


def upgrade() -> None:
    """Apply this database revision."""
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    """Reverse this database revision."""
    ${downgrades if downgrades else "pass"}
