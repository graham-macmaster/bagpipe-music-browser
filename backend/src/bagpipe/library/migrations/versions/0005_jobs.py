"""runs, jobs and paid readings"""

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"


def _id() -> "sa.Column[int]":
    return sa.Column("id", sa.Integer(), nullable=False)


def _user() -> "list[sa.schema.SchemaItem]":
    return [
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
    ]


def _created() -> "sa.Column[datetime]":
    return sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "runs",
        _id(),
        *_user(),
        sa.Column("limit_usd", sa.Float(), nullable=False),
        sa.Column("batch", sa.Boolean(), nullable=False),
        _created(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "jobs",
        _id(),
        *_user(),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("drive_file_id", sa.Text(), nullable=True),
        sa.Column("source_sha256", sa.Text(), nullable=False),
        sa.Column("hint", sa.Text(), nullable=False),
        sa.Column("book_title", sa.Text(), nullable=True),
        sa.Column("pages", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("batch_id", sa.Text(), nullable=True),
        sa.Column("tunes", sa.Integer(), nullable=False),
        _created(),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "readings",
        _id(),
        *_user(),
        sa.Column("source_sha256", sa.Text(), nullable=False),
        sa.Column("source_page", sa.Integer(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("analysis", postgresql.JSONB(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("draft", postgresql.JSONB(), nullable=True),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=True),
        _created(),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "source_sha256", "source_page", "version"),
    )
    for table, column in (
        ("runs", "user_id"),
        ("jobs", "user_id"),
        ("jobs", "run_id"),
        ("readings", "user_id"),
    ):
        op.create_index(f"ix_{table}_{column}", table, [column])
    op.add_column("pages", sa.Column("reading_version", sa.Text(), nullable=True))
