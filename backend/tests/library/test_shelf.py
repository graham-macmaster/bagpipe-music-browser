import pytest
from sqlalchemy.orm import Session

from bagpipe.library import shelf
from bagpipe.library.models import Book, Import, Page, Segment, Tune, TuneIdentity, User

SHA = "a" * 64


@pytest.fixture
def user(session: Session) -> int:
    found = User(email="reader@example.test")
    session.add(found)
    session.flush()
    return found.id


def add_file(
    session: Session,
    user_id: int,
    count: int,
    *,
    sha: str = SHA,
    name: str = "Some Book.pdf",
    titles: tuple[str | None, ...] = (),
) -> list[Page]:
    """Pages of one file; `titles` gives the old book record of each page in turn."""
    record = Import(user_id=user_id, root_path=f"/nowhere/{sha[:8]}", cost_usd=0)
    session.add(record)
    books: dict[str, Book] = {}
    for title in dict.fromkeys(t for t in titles if t):
        books[title] = Book(
            user_id=user_id,
            key=f"{sha[:8]}{title}",
            title=title,
            is_partial=False,
            partial_by_hint=False,
        )
        session.add(books[title])
    session.flush()
    pages = []
    # Backwards, so that only sorting can put them in order.
    for number in range(count, 0, -1):
        title = titles[number - 1] if number <= len(titles) else None
        pages.append(
            Page(
                user_id=user_id,
                import_id=record.id,
                book_id=books[title].id if title else None,
                source_name=name,
                source_sha256=sha,
                source_page=number,
                seq=number,
                attribution="book" if title else "loose",
                image_path=f"{number}.jpg",
                error="unreadable" if number == 2 else None,
            )
        )
    session.add_all(pages)
    session.flush()
    return pages[::-1]


def add_tune(session: Session, user_id: int, *pages: Page) -> Tune:
    identity = TuneIdentity(user_id=user_id, title="T", search_title="t")
    session.add(identity)
    session.flush()
    tune = Tune(
        user_id=user_id,
        identity_id=identity.id,
        import_id=pages[0].import_id,
        title="T",
        read_title="T",
        alt_titles=[],
        search_text="t",
        attribution="loose",
        confidence="high",
        flags=[],
        edited_fields=[],
        reviewed=False,
        identity_locked=False,
    )
    tune.segments = [
        Segment(user_id=user_id, page_id=p.id, position=i, x0=0, y0=0, x1=1, y1=1)
        for i, p in enumerate(pages)
    ]
    session.add(tune)
    session.flush()
    return tune


def test_a_pdf_of_ten_pages_is_a_book(session: Session, user: int) -> None:
    add_file(session, user, 9, sha="b" * 64)
    pages = add_file(session, user, 10, name="Long.PDF")
    add_tune(session, user, pages[0], pages[1])
    add_tune(session, user, pages[4])
    (book,) = shelf.shelf(session, user).values()
    assert (book.id, book.name, book.pages, book.tunes) == (SHA, "Long", 10, 2)


def test_pictures_are_not_books(session: Session, user: int) -> None:
    add_file(session, user, 12, name="photos.jpg")
    assert shelf.shelf(session, user) == {}


def test_pages_come_in_file_order_including_unbooked_and_failed(
    session: Session, user: int
) -> None:
    add_file(session, user, 11, titles=("One", None, "Two"))
    found = shelf.pages_of(session, user, SHA)
    assert [p.source_page for p in found] == list(range(1, 12))


def test_name_is_the_commonest_title_else_the_file_name(session: Session, user: int) -> None:
    add_file(session, user, 10, titles=("Rare", "Common", "Common", None, None, None))
    add_file(session, user, 10, sha="b" * 64, name="a scan.pdf")
    assert [b.name for b in shelf.shelf(session, user).values()] == ["a scan", "Common"]


def test_a_typed_name_wins_and_blank_restores_the_suggestion(session: Session, user: int) -> None:
    add_file(session, user, 10)
    shelf.rename(session, user, SHA, "  My Book ")
    assert shelf.shelf(session, user)[SHA].name == "My Book"
    shelf.rename(session, user, SHA, "Other")
    assert shelf.shelf(session, user)[SHA].name == "Other"
    shelf.rename(session, user, SHA, "  ")
    assert shelf.shelf(session, user)[SHA].name == "Some Book"


def test_renaming_an_unknown_book_fails(session: Session, user: int) -> None:
    add_file(session, user, 9)
    with pytest.raises(LookupError):
        shelf.rename(session, user, SHA, "Too short to be one")


def test_another_users_pages_are_not_seen(session: Session, user: int) -> None:
    other = User(email="other@example.test")
    session.add(other)
    session.flush()
    add_file(session, other.id, 10)
    assert shelf.shelf(session, user) == {}
    with pytest.raises(LookupError):
        shelf.pages_of(session, user, SHA)
