"""A migrated throwaway Postgres database shared by library and API tests."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.orm import Session

from bagpipe.library.db import database_url, make_engine, migrate
from bagpipe.library.models import User


@contextmanager
def throwaway_database() -> Iterator[str]:
    server = make_url(database_url())
    name = f"bagpipe_test_{uuid.uuid4().hex[:10]}"
    admin = create_engine(server.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"CREATE DATABASE {name}"))
    try:
        yield server.set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        admin.dispose()


@pytest.fixture(scope="session")
def database() -> Iterator[str]:
    with throwaway_database() as url:
        migrate(url)
        yield url


@pytest.fixture
def fresh_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """An empty database for code that commits, such as the command line."""
    with throwaway_database() as url:
        monkeypatch.setenv("BAGPIPE_DATABASE_URL", url)
        yield url


@pytest.fixture
def engine(database: str) -> Iterator[Engine]:
    engine = make_engine(database)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """Everything, commits included, is rolled back after the test."""
    with engine.connect() as connection:
        outer = connection.begin()
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            yield session
        outer.rollback()


@pytest.fixture
def user_id(session: Session) -> int:
    user = User(email="piper@example.test")
    session.add(user)
    session.flush()
    return user.id
