"""Database connection and migrations."""

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine

DEFAULT_URL = "postgresql+psycopg://bagpipe:bagpipe@127.0.0.1:5433/bagpipe"
_MIGRATIONS = Path(__file__).parent / "migrations"


def database_url() -> str:
    return os.environ.get("BAGPIPE_DATABASE_URL") or DEFAULT_URL


def make_engine(url: str | None = None) -> Engine:
    return create_engine(url or database_url())


def migrate(url: str) -> None:
    config = Config()
    config.set_main_option("script_location", str(_MIGRATIONS))
    config.attributes["url"] = url
    command.upgrade(config, "head")
