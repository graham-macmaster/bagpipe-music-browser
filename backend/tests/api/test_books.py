from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from bagpipe.api.app import create_app
from bagpipe.jobs import reread
from bagpipe.library.db import local_user, make_engine, migrate
from tests.library.test_shelf import SHA, add_file, add_tune

SHORT = "b" * 64


@dataclass
class Shelf:
    client: TestClient
    session: Session
    user: int
    page_ids: list[int]
    long_tune: int
    short_tune: int

    def source(self, tune_id: int) -> tuple[str, Any]:
        found = self.client.get(f"/api/tunes/{tune_id}").json()
        return found["source"], found["book"]


@pytest.fixture
def shelved(fresh_database: str) -> Iterator[Shelf]:
    migrate(fresh_database)
    engine = make_engine(fresh_database)
    with Session(engine) as session:
        user = local_user(session)
        # Page 5 has no old book record, yet is part of the book.
        pages = add_file(session, user, 10, titles=("Guards",) * 3)
        short = add_file(session, user, 2, sha=SHORT, name="sheet.pdf", titles=("Guards",))
        pages[4].printed_page_number = "31"
        pages[5].printed_page_number = "7"
        two_pages = add_tune(session, user, pages[4], pages[5])
        loose = add_tune(session, user, short[0])
        session.commit()
        ids = [p.id for p in pages]
        with TestClient(create_app(engine), base_url="http://localhost") as client:
            yield Shelf(client, session, user, ids, two_pages.id, loose.id)
    engine.dispose()


def test_books_are_listed_and_opened(shelved: Shelf) -> None:
    listed = shelved.client.get("/api/books").json()
    assert listed == [{"id": SHA, "name": "Guards", "pages": 10, "tunes": 1}]
    book = shelved.client.get(f"/api/books/{SHA}").json()
    assert (book["id"], book["name"], len(book["pages"])) == (SHA, "Guards", 10)
    assert [p["number"] for p in book["pages"]] == list(range(1, 11))
    assert book["pages"][4] == {
        "page_id": shelved.page_ids[4],
        "number": 5,
        "printed": "31",
        "tunes": [{"id": shelved.long_tune, "title": "T", "box": [0, 0, 1, 1]}],
    }
    # A tune that runs on is on both pages.
    assert [t["id"] for t in book["pages"][5]["tunes"]] == [shelved.long_tune]
    assert book["pages"][0]["tunes"] == []


def test_renaming_shows_everywhere_and_blank_undoes_it(shelved: Shelf) -> None:
    renamed = shelved.client.put(f"/api/books/{SHA}/name", json={"name": "Mine"})
    assert renamed.json()["name"] == "Mine"
    assert shelved.source(shelved.long_tune)[0] == "Mine, p. 5 (printed 31)"
    assert shelved.client.put(f"/api/books/{SHA}/name", json={"name": " "}).status_code == 200
    assert shelved.client.get("/api/books").json()[0]["name"] == "Guards"


@pytest.mark.parametrize("book_id", ["c" * 64, SHORT, "nonsense"])
def test_there_is_no_such_book(shelved: Shelf, book_id: str) -> None:
    expected = 422 if book_id == "nonsense" else 404
    assert shelved.client.get(f"/api/books/{book_id}").status_code == expected
    put = shelved.client.put(f"/api/books/{book_id}/name", json={"name": "x"})
    assert put.status_code == expected


def test_labels_say_where_in_the_book(shelved: Shelf) -> None:
    assert shelved.source(shelved.long_tune) == (
        "Guards, p. 5 (printed 31)",
        {"id": SHA, "page": 5},
    )
    assert shelved.source(shelved.short_tune) == ("Loose sheet", None)


def test_a_printed_number_like_the_position_is_not_repeated(shelved: Shelf) -> None:
    from bagpipe.library.models import Page

    shelved.session.get_one(Page, shelved.page_ids[4]).printed_page_number = "5"
    shelved.session.commit()
    assert shelved.source(shelved.long_tune)[0] == "Guards, p. 5"


def test_search_filters_by_these_books(shelved: Shelf) -> None:
    def ids(**params: str) -> list[int]:
        found = shelved.client.get("/api/search", params=params).json()
        return sorted(t["id"] for r in found["results"] for t in r["settings"])

    assert ids(book_id=SHA) == [shelved.long_tune]
    assert ids(source="book") == [shelved.long_tune]
    assert ids(source="loose") == [shelved.short_tune]


def test_reading_a_book_again_takes_every_page(shelved: Shelf) -> None:
    found = reread.chosen(shelved.session, shelved.user, "v2", book_id=SHA)
    assert sorted(found) == sorted(shelved.page_ids)
