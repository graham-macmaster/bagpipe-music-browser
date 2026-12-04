"""cloud storage"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def _user_column(*, autoincrement: bool = True) -> list[sa.schema.SchemaItem]:
    return [
        sa.Column("user_id", sa.Integer(), nullable=False, autoincrement=autoincrement),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
    ]


def upgrade() -> None:
    op.create_table(
        "storage_connections",
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("refresh_token", sa.LargeBinary(), nullable=False),
        sa.Column("connected_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        *_user_column(autoincrement=False),
        sa.PrimaryKeyConstraint("user_id"),
    )
    for table, columns, key in (
        ("storage_folders", ("path", "file_id"), "path"),
        ("source_files", ("sha256", "name", "file_id"), "sha256"),
    ):
        op.create_table(
            table,
            sa.Column("id", sa.Integer(), nullable=False),
            *[sa.Column(name, sa.Text(), nullable=False) for name in columns],
            *_user_column(),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", key),
        )
        op.create_index(f"ix_{table}_user_id", table, ["user_id"])
    for table, columns in (
        ("pages", ("image_file_id", "image_md5")),
        ("tunes", ("pdf_file_id", "pdf_md5")),
    ):
        for name in columns:
            op.add_column(table, sa.Column(name, sa.Text(), nullable=True))
