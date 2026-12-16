"""The library's details as plain data. Not the music, passcode or sign-in."""

import secrets
from datetime import datetime
from typing import Any

from sqlalchemy import delete, exists, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from bagpipe.library.models import (
    Base,
    Book,
    BookName,
    Flag,
    IdentitySuggestion,
    Import,
    Lineage,
    ListTune,
    Page,
    Proposal,
    Reading,
    Segment,
    SourceFile,
    StorageFolder,
    Tune,
    TuneIdentity,
    TuneList,
)

VERSION = 1
# In an order where each row's references come before it.
_TABLES: list[tuple[str, type[Base], dict[str, str]]] = [
    ("imports", Import, {}),
    ("books", Book, {}),
    ("identities", TuneIdentity, {}),
    ("pages", Page, {"import_id": "imports", "book_id": "books"}),
    ("tunes", Tune, {"identity_id": "identities", "import_id": "imports", "book_id": "books"}),
    ("segments", Segment, {"tune_id": "tunes", "page_id": "pages"}),
    ("suggestions", IdentitySuggestion, {"tune_id": "tunes", "identity_id": "identities"}),
    ("storage_folders", StorageFolder, {}),
    ("source_files", SourceFile, {}),
    ("readings", Reading, {}),
    ("flags", Flag, {"tune_id": "tunes"}),
    ("proposals", Proposal, {}),
    ("book_names", BookName, {}),
    ("lists", TuneList, {}),
    ("list_tunes", ListTune, {"list_id": "lists", "tune_id": "tunes"}),
]
# Added since version 1 was first written.
_LATER = {"readings", "flags", "proposals", "book_names", "lists", "list_tunes"}
_NEW_COLUMNS = {"reading_version"}


def _columns(model: type[Base]) -> list[str]:
    return [c.name for c in model.__table__.columns if c.name != "user_id"]


def lineage(session: Session, user_id: int) -> str:
    row = session.get(Lineage, user_id)
    if row is None:
        row = Lineage(user_id=user_id, key=secrets.token_hex(4))
        session.add(row)
        session.flush()
    return row.key


def export(session: Session, user_id: int) -> dict[str, Any]:
    data: dict[str, Any] = {"version": VERSION, "library": lineage(session, user_id)}
    for name, model, _ in _TABLES:
        table = model.__table__
        rows = session.execute(select(table).where(table.c.user_id == user_id).order_by(table.c.id))
        data[name] = [
            {
                # Runs and jobs are not kept: only what was paid for.
                column: None
                if column in ("run_id", "job_id")
                else value.isoformat()
                if isinstance(value, datetime)
                else value
                for column in _columns(model)
                for value in [row._mapping[column]]
            }
            for row in rows
        ]
    return data


def _held(session: Session, user_id: int, values: dict[str, Any]) -> bool:
    """Whether this page was paid for here too, before the restore."""
    same = [
        getattr(Reading, name) == values[name]
        for name in ("source_sha256", "source_page", "version")
    ]
    return bool(session.scalar(select(exists().where(Reading.user_id == user_id, *same))))


def restore(session: Session, user_id: int, data: Any) -> None:
    """Fill an empty library from `export`'s data. The caller commits or rolls back."""
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise ValueError("this is not a backup this version of Bagpipe can read")
    for table in (Import, Book, Page, Tune, TuneIdentity):
        if session.scalar(select(exists().where(table.__table__.c.user_id == user_id))):
            raise ValueError("restore needs an empty library")
    for cached in (StorageFolder, SourceFile):
        session.execute(delete(cached).where(cached.user_id == user_id))

    key = data.get("library")
    if not isinstance(key, str) or not key.isalnum():
        raise ValueError("the backup is damaged")
    session.execute(delete(Lineage).where(Lineage.user_id == user_id))
    session.add(Lineage(user_id=user_id, key=key))
    numbers: dict[str, dict[int, int]] = {}
    try:
        for name, model, references in _TABLES:
            numbers[name] = {}
            found_rows = data.get(name, []) if name in _LATER else data[name]
            for found in found_rows:
                # Columns added since a backup was made are left empty.
                values = {
                    column: found.get(column) if column in _NEW_COLUMNS else found[column]
                    for column in _columns(model)
                    if column != "id"
                }
                if model is Reading and _held(session, user_id, values):
                    continue
                if model is Proposal:
                    # Pages may have left the library since; they are not in the backup.
                    held = numbers["pages"]
                    values["page_ids"] = [held[i] for i in values["page_ids"] if i in held]
                    if not values["page_ids"]:
                        continue
                for column, target in references.items():
                    if values[column] is not None:
                        values[column] = numbers[target][values[column]]
                if "created_at" in values:
                    values["created_at"] = datetime.fromisoformat(values["created_at"])
                row = model(user_id=user_id, **values)
                session.add(row)
                session.flush()
                numbers[name][found["id"]] = row.id  # type: ignore[attr-defined,unused-ignore]
    except (KeyError, TypeError, SQLAlchemyError) as error:
        raise ValueError("the backup is damaged") from error
