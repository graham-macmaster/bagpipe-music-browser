"""what a batch not yet collected is expected to cost"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.add_column("jobs", sa.Column("reserved_usd", sa.Float(), server_default="0", nullable=False))


def downgrade() -> None:
    op.drop_column("jobs", "reserved_usd")
