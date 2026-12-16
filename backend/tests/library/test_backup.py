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
from bagpipe.library.models import (
    BookName,
    Flag,
    ListTune,
    Page,
    Proposal,
    Reading,
    Run,
    StorageConnection,
    Tune,
    TuneList,
    User,
)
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
        "book_names",
        "books",
        "flags",
        "identities",
        "imports",
        "library",
        "list_tunes",
        "lists",
        "pages",
        "proposals",
        "readings",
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


def reading(user_id: int, **values: Any) -> Reading:
    row: dict[str, Any] = {"source_sha256": "abc", "source_page": 1, "version": "v1"}
    return Reading(user_id=user_id, cost_usd=0.04, **{**row, **values})


def test_readings_are_backed_up_and_restored(library: Library) -> None:
    with library.session() as session, session.begin():
        run = Run(user_id=library.user_id, limit_usd=10, batch=False)
        session.add(run)
        session.flush()
        analysis = {"kind": "music"}
        session.add(reading(library.user_id, analysis=analysis, run_id=run.id))
    data = saved(library)
    assert data["readings"][0]["run_id"] is None
    with throwaway_database() as url:
        migrate(url)
        engine = make_engine(url)
        with Session(engine) as session, session.begin():
            user_id = local_user(session)
            # Paid for here before restoring: it stays, and does not clash.
            session.add(reading(user_id, error="unreadable"))
            session.flush()
            restore(session, user_id, data)
        with Session(engine) as session:
            (found,) = session.scalars(select(Reading))
            assert found.error == "unreadable"
        engine.dispose()
    with throwaway_database() as url:
        migrate(url)
        engine = make_engine(url)
        with Session(engine) as session, session.begin():
            restore(session, local_user(session), data)
        with Session(engine) as session:
            (found,) = session.scalars(select(Reading))
            assert (found.analysis, found.cost_usd, found.draft) == (analysis, 0.04, None)
        engine.dispose()


def test_a_backup_without_readings_restores(library: Library) -> None:
    data = saved(library)
    del data["readings"]
    with throwaway_database() as url:
        migrate(url)
        engine = make_engine(url)
        with Session(engine) as session, session.begin():
            restore(session, local_user(session), data)
        engine.dispose()


def test_flags_are_backed_up_and_old_backups_restore(library: Library) -> None:
    march = library.tunes()[0]
    with library.session() as session, session.begin():
        session.add(Flag(user_id=library.user_id, tune_id=march.id, note="wrong key"))
    data = saved(library)
    old = {name: rows for name, rows in data.items() if name != "flags"}
    for found, notes in ((data, ["wrong key"]), (old, [])):
        with throwaway_database() as url:
            migrate(url)
            engine = make_engine(url)
            with Session(engine) as session, session.begin():
                restore(session, local_user(session), found)
            with Session(engine) as session:
                flags = list(session.scalars(select(Flag)))
                assert [f.note for f in flags] == notes
                if flags:
                    assert session.get_one(Tune, flags[0].tune_id).title == "My March"
            engine.dispose()


def test_lists_are_backed_up_and_old_backups_restore(library: Library) -> None:
    first, second = library.tunes()[:2]
    with library.session() as session, session.begin():
        made = TuneList(user_id=library.user_id, name="Set")
        session.add(made)
        session.flush()
        for position, tune in enumerate((second, first)):
            session.add(
                ListTune(
                    user_id=library.user_id, list_id=made.id, tune_id=tune.id, position=position
                )
            )
        titles = [second.title, first.title]
    data = saved(library)
    old = {name: rows for name, rows in data.items() if name not in ("lists", "list_tunes")}
    for found, expected in ((data, [("Set", titles)]), (old, [])):
        with throwaway_database() as url:
            migrate(url)
            engine = make_engine(url)
            with Session(engine) as session, session.begin():
                restore(session, local_user(session), found)
            with Session(engine) as session:
                got = [
                    (
                        row.name,
                        [
                            session.get_one(Tune, link.tune_id).title
                            for link in session.scalars(
                                select(ListTune)
                                .where(ListTune.list_id == row.id)
                                .order_by(ListTune.position)
                            )
                        ],
                    )
                    for row in session.scalars(select(TuneList))
                ]
                assert got == expected
            engine.dispose()


def test_proposals_are_restored_onto_the_new_page_rows(library: Library) -> None:
    with library.session() as session, session.begin():
        page = session.scalars(select(Page).order_by(Page.id.desc())).first()
        assert page
        name = page.image_file_id
        session.add(
            Proposal(user_id=library.user_id, page_ids=[page.id], version="v2", state="pending")
        )
    data = saved(library)
    with throwaway_database() as url:
        migrate(url)
        engine = make_engine(url)
        with Session(engine) as session, session.begin():
            restore(session, local_user(session), data)
        with Session(engine) as session:
            (found,) = session.scalars(select(Proposal))
            assert session.get_one(Page, found.page_ids[0]).image_file_id == name
            assert found.job_id is None
        engine.dispose()


def test_a_proposal_for_pages_since_removed_does_not_spoil_the_backup(library: Library) -> None:
    with library.session() as session, session.begin():
        page = session.scalars(select(Page)).first()
        assert page
        for ids, state in (([page.id, 999999], "accepted"), ([999999], "discarded")):
            session.add(Proposal(user_id=library.user_id, page_ids=ids, version="v2", state=state))
    data = saved(library)
    with throwaway_database() as url:
        migrate(url)
        engine = make_engine(url)
        with Session(engine) as session, session.begin():
            restore(session, local_user(session), data)
        with Session(engine) as session:
            (found,) = session.scalars(select(Proposal))
            assert (found.state, len(found.page_ids)) == ("accepted", 1)
        engine.dispose()


def test_book_names_are_backed_up_and_old_backups_restore(library: Library) -> None:
    with library.session() as session, session.begin():
        session.add(BookName(user_id=library.user_id, source_sha256="a" * 64, name="Mine"))
    data = saved(library)
    old = {name: rows for name, rows in data.items() if name != "book_names"}
    for found, names in ((data, ["Mine"]), (old, [])):
        with throwaway_database() as url:
            migrate(url)
            engine = make_engine(url)
            with Session(engine) as session, session.begin():
                restore(session, local_user(session), found)
            with Session(engine) as session:
                assert [b.name for b in session.scalars(select(BookName))] == names
            engine.dispose()
