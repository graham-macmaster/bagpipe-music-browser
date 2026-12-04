import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from bagpipe.library.access import set_passcode
from bagpipe.library.backup import export, restore
from bagpipe.library.db import local_user, make_engine, migrate
from bagpipe.library.edit import update_tune
from bagpipe.library.identity import own_tune
from bagpipe.library.models import StorageConnection, User
from bagpipe.library.search import Query, search
from bagpipe.storage.push import push
from tests.conftest_db import throwaway_database
from tests.storage.outputs import Library, make_library


@pytest.fixture
def library(fresh_database: str, tmp_path: Path) -> Iterator[Library]:
    made = make_library(fresh_database, tmp_path)
    push(made.session, made.user_id, made.fake, [made.sources])
    march = made.tunes()[0]
    with made.session() as session, session.begin():
        update_tune(
            session, made.user_id, march.id, {"title": "My March", "parts": 4, "reviewed": True}
        )
        set_passcode(session, made.user_id, "open sesame")
        session.add(
            StorageConnection(user_id=made.user_id, provider="google", refresh_token=b"sealed")
        )
    yield made
    made.engine.dispose()


def saved(library: Library) -> dict[str, Any]:
    with library.session() as session, session.begin():
        data: dict[str, Any] = json.loads(json.dumps(export(session, library.user_id)))
    return data


def seen(session: Session, user_id: int) -> list[Any]:
    """What a person sees, without row numbers."""
    _, groups = search(session, user_id, Query())
    found = []
    for group in groups:
        for tune in group.settings:
            full = own_tune(session, user_id, tune.id)
            found.append(
                (
                    group.identity.title,
                    full.title,
                    full.parts,
                    full.reviewed,
                    full.edited_fields,
                    full.pdf_file_id,
                    [(s.page.image_file_id, s.x0, s.y0) for s in full.segments],
                )
            )
    return found


def test_restore_reproduces_the_library(library: Library) -> None:
    data = saved(library)
    with library.session() as session:
        before = seen(session, library.user_id)
    with throwaway_database() as url:
        migrate(url)
        engine = make_engine(url)
        with Session(engine) as session, session.begin():
            # Row numbers differ from the ones in the backup.
            session.add(User(email="someone@example.test"))
            session.flush()
            user_id = local_user(session)
            restore(session, user_id, data)
        with Session(engine) as session:
            assert seen(session, user_id) == before
            again = export(session, user_id)
            skip = ("version", "library")
            assert {k: len(v) for k, v in again.items() if k not in skip} == {
                k: len(v) for k, v in data.items() if k not in skip
            }
            assert again["library"] == data["library"]
        engine.dispose()


def test_restore_refuses_a_library_with_tunes(library: Library) -> None:
    data = saved(library)
    with library.session() as session, pytest.raises(ValueError, match="empty"):
        restore(session, library.user_id, data)
    assert saved(library) == data


@pytest.mark.parametrize(
    "data", [{"version": 2}, {}, {"version": 1}, {"version": 1, "imports": [{"nope": 1}]}, []]
)
def test_restore_refuses_what_it_does_not_understand(session: Session, data: Any) -> None:
    user = User(email="new@example.test")
    session.add(user)
    session.flush()
    with pytest.raises(ValueError):
        restore(session, user.id, data)


def test_export_has_no_secrets(library: Library) -> None:
    data = saved(library)
    text = json.dumps(data)
    assert sorted(data) == [
        "books",
        "identities",
        "imports",
        "library",
        "pages",
        "segments",
        "source_files",
        "storage_folders",
        "suggestions",
        "tunes",
        "version",
    ]
    for secret in ("local@localhost", "sealed", "refresh_token", "passcode", "user_id"):
        assert secret not in text
    with library.session() as session:
        assert session.scalar(select(User.id))
