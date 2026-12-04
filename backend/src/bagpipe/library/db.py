"""Database connection and migrations."""

import os
from pathlib import Path

import procrastinate.contrib.alembic
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from bagpipe.library.models import User

DEFAULT_URL = "postgresql+psycopg://bagpipe:bagpipe@127.0.0.1:5433/bagpipe"
_MIGRATIONS = Path(__file__).parent / "migrations"
LOCAL_USER = "local@localhost"


def database_url() -> str:
    return os.environ.get("BAGPIPE_DATABASE_URL") or DEFAULT_URL


def make_engine(url: str | None = None) -> Engine:
    return create_engine(url or database_url())


def local_user(session: Session) -> int:
    """The one user of a local install. Sign-in arrives in a later phase."""
    user = session.scalar(select(User).where(User.email == LOCAL_USER))
    if user is None:
        user = User(email=LOCAL_USER)
        session.add(user)
        session.flush()
    return user.id


def alembic_config(url: str) -> Config:
    """Our revisions, and the job queue's own."""
    config = Config()
    config.set_main_option("script_location", str(_MIGRATIONS))
    config.set_main_option("path_separator", "os")
    queue = Path(procrastinate.contrib.alembic.__file__).parent / "versions"
    config.set_main_option(
        "version_locations", os.pathsep.join([str(_MIGRATIONS / "versions"), str(queue)])
    )
    config.attributes["url"] = url
    return config


def migrate(url: str) -> None:
    command.upgrade(alembic_config(url), "heads")
