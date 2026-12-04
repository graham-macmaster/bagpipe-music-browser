"""Library tables. Every row belongs to a user."""

from datetime import datetime
from typing import ClassVar

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {str: Text, list[str]: ARRAY(String)}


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
