"""Library tables. Every row belongs to a user."""

from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {str: Text, list[str]: ARRAY(String), list[int]: ARRAY(Integer)}


def _user() -> Mapped[int]:
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(unique=True)


class Access(Base):
    """A user's passcode, and the key that signs their sessions."""

    __tablename__ = "access"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    salt: Mapped[bytes]
    passcode_hash: Mapped[bytes]
    secret: Mapped[bytes]


class StorageConnection(Base):
    """A user's sign-in to their own cloud storage."""

    __tablename__ = "storage_connections"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    provider: Mapped[str]
    refresh_token: Mapped[bytes]  # encrypted
    connected_at: Mapped[datetime] = mapped_column(server_default=func.now())


class StorageFolder(Base):
    """A folder the app made in storage, by its path below the user's drive."""

    __tablename__ = "storage_folders"
    __table_args__ = (UniqueConstraint("user_id", "path"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    path: Mapped[str]
    file_id: Mapped[str]


class SourceFile(Base):
    """The copy in storage of a file that music was read from."""

    __tablename__ = "source_files"
    __table_args__ = (UniqueConstraint("user_id", "sha256"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    sha256: Mapped[str]
    name: Mapped[str]
    file_id: Mapped[str]


class Run(Base):
    """What one confirmation allowed to be spent."""

    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    limit_usd: Mapped[float]
    batch: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Job(Base):
    """One source file being read in the background."""

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str]  # add, reread
    name: Mapped[str]
    drive_file_id: Mapped[str | None]  # the file picked, until it has been copied
    source_sha256: Mapped[str]
    hint: Mapped[str]
    book_title: Mapped[str | None]
    pages: Mapped[list[int]]  # source pages, from 1
    state: Mapped[str]  # waiting, reading, sending, batch, done, failed, paused, stopped
    reason: Mapped[str | None]
    batch_id: Mapped[str | None]
    # The estimate for a batch sent, or perhaps sent, and not yet collected.
    reserved_usd: Mapped[float] = mapped_column(default=0, server_default="0")
    tunes: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Reading(Base):
    """What reading one source page gave. Paid for, so kept and never paid for twice."""

    __tablename__ = "readings"
    __table_args__ = (UniqueConstraint("user_id", "source_sha256", "source_page", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    source_sha256: Mapped[str]
    source_page: Mapped[int]
    version: Mapped[str]
    # Finished when either is set.
    analysis: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str | None]
    # A first pass from a batch, waiting for the second.
    draft: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    cost_usd: Mapped[float]
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Flag(Base):
    """A person's mark that a tune was read wrongly."""

    __tablename__ = "flags"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    tune_id: Mapped[int] = mapped_column(ForeignKey("tunes.id", ondelete="CASCADE"), unique=True)
    note: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class TuneList(Base):
    """A named, ordered list of tunes that a person made."""

    __tablename__ = "lists"
    __table_args__ = (UniqueConstraint("user_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    name: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ListTune(Base):
    """A tune's place in a list; positions run from 0 with no gaps."""

    __tablename__ = "list_tunes"
    __table_args__ = (UniqueConstraint("list_id", "tune_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    list_id: Mapped[int] = mapped_column(ForeignKey("lists.id", ondelete="CASCADE"), index=True)
    tune_id: Mapped[int] = mapped_column(ForeignKey("tunes.id", ondelete="CASCADE"))
    position: Mapped[int]


class Proposal(Base):
    """A new reading of some pages, waiting for a person to accept or discard."""

    __tablename__ = "proposals"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    page_ids: Mapped[list[int]]
    version: Mapped[str]
    state: Mapped[str]  # pending, accepted, discarded
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Lineage(Base):
    """Tells one library's backups from another's. A restore carries it over."""

    __tablename__ = "lineages"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    key: Mapped[str]


class Import(Base):
    __tablename__ = "imports"
    __table_args__ = (UniqueConstraint("user_id", "root_path"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    root_path: Mapped[str]
    cost_usd: Mapped[float]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Book(Base):
    __tablename__ = "books"
    __table_args__ = (UniqueConstraint("user_id", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    key: Mapped[str]
    title: Mapped[str]
    editor: Mapped[str | None]
    volume: Mapped[str | None]
    is_partial: Mapped[bool]
    partial_by_hint: Mapped[bool]


class BookName(Base):
    """The name a person typed for a book, which is one source file."""

    __tablename__ = "book_names"
    __table_args__ = (UniqueConstraint("user_id", "source_sha256"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    source_sha256: Mapped[str]
    name: Mapped[str]


class Page(Base):
    __tablename__ = "pages"
    __table_args__ = (UniqueConstraint("user_id", "source_sha256", "source_page"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    import_id: Mapped[int] = mapped_column(ForeignKey("imports.id", ondelete="CASCADE"))
    book_id: Mapped[int | None] = mapped_column(ForeignKey("books.id", ondelete="SET NULL"))
    source_name: Mapped[str]
    source_sha256: Mapped[str]
    source_page: Mapped[int]
    seq: Mapped[int]
    printed_page_number: Mapped[str | None]
    kind: Mapped[str | None]
    attribution: Mapped[str]
    image_path: Mapped[str]
    # Stored when both are set; an id alone means the stored copy is out of date.
    image_file_id: Mapped[str | None]
    image_md5: Mapped[str | None]
    error: Mapped[str | None]
    # The reading method that last read it; None for pages loaded from a folder.
    reading_version: Mapped[str | None]
    # Degrees clockwise to turn the scan upright: 0, 90, 180 or 270. Set by a person.
    rotation: Mapped[int] = mapped_column(default=0, server_default="0")

    parent: Mapped[Import] = relationship()


class TuneIdentity(Base):
    __tablename__ = "tune_identities"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    title: Mapped[str]
    search_title: Mapped[str]
    composer: Mapped[str | None]
    tune_type: Mapped[str | None]


class Tune(Base):
    """One setting of a tune, from one source."""

    __tablename__ = "tunes"
    __table_args__ = (
        Index(
            "ix_tunes_search_text",
            "search_text",
            postgresql_using="gin",
            postgresql_ops={"search_text": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    identity_id: Mapped[int] = mapped_column(ForeignKey("tune_identities.id"), index=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("imports.id", ondelete="CASCADE"))
    book_id: Mapped[int | None] = mapped_column(ForeignKey("books.id", ondelete="SET NULL"))
    title: Mapped[str]
    read_title: Mapped[str]  # as last read, whatever a person has renamed it to
    alt_titles: Mapped[list[str]]
    composer: Mapped[str | None]
    arranger: Mapped[str | None]
    tune_type: Mapped[str | None]
    time_signature: Mapped[str | None]
    parts: Mapped[int | None]
    confidence: Mapped[str]
    flags: Mapped[list[str]]
    attribution: Mapped[str]
    printed_page_number: Mapped[str | None]
    file_path: Mapped[str | None]
    pdf_file_id: Mapped[str | None]
    pdf_md5: Mapped[str | None]
    search_text: Mapped[str]
    reviewed: Mapped[bool] = mapped_column(default=False)
    edited_fields: Mapped[list[str]] = mapped_column(default=list)
    identity_locked: Mapped[bool] = mapped_column(default=False)

    identity: Mapped[TuneIdentity] = relationship()
    book: Mapped[Book | None] = relationship()
    parent: Mapped[Import] = relationship()  # the folder holding file_path
    segments: Mapped[list["Segment"]] = relationship(
        order_by="Segment.position", cascade="all, delete-orphan"
    )


class Segment(Base):
    __tablename__ = "segments"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    tune_id: Mapped[int] = mapped_column(ForeignKey("tunes.id", ondelete="CASCADE"), index=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]
    x0: Mapped[float]
    y0: Mapped[float]
    x1: Mapped[float]
    y1: Mapped[float]

    page: Mapped[Page] = relationship()


class IdentitySuggestion(Base):
    __tablename__ = "identity_suggestions"
    __table_args__ = (UniqueConstraint("tune_id", "identity_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user()
    tune_id: Mapped[int] = mapped_column(ForeignKey("tunes.id", ondelete="CASCADE"))
    identity_id: Mapped[int] = mapped_column(ForeignKey("tune_identities.id", ondelete="CASCADE"))
    score: Mapped[float]
    dismissed: Mapped[bool] = mapped_column(default=False)
