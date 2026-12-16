from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine

from bagpipe.library.models import Base


def test_migration_matches_models(engine: Engine) -> None:
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            # The job queue looks after its own tables.
            opts={
                "include_name": lambda name, kind, _: not (name or "").startswith("procrastinate_")
            },
        )
        assert compare_metadata(context, Base.metadata) == []


def test_every_table_is_scoped_by_user() -> None:
    tables = [t for t in Base.metadata.tables.values() if t.name != "users"]
    assert len(tables) == 20
    assert all("user_id" in t.c for t in tables)
