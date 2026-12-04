"""The user's connected storage, ready to use."""

import threading

import httpx
from sqlalchemy.orm import Session

from bagpipe.library.models import StorageConnection
from bagpipe.storage.base import AuthLapsed
from bagpipe.storage.config import google_client
from bagpipe.storage.google import GoogleDrive
from bagpipe.storage.oauth import Tokens
from bagpipe.storage.vault import VaultError, unseal


class NotConnected(AuthLapsed):
    pass


def connected_tokens(session: Session, user_id: int, http: httpx.Client) -> Tokens:
    client = google_client()
    if client is None:
        raise NotConnected("Google Drive is not set up; see the README")
    row = session.get(StorageConnection, user_id)
    if row is None:
        raise NotConnected("connect Google Drive first, in the app")
    try:
        return Tokens(http, client, unseal(row.refresh_token))
    except VaultError as error:
        raise NotConnected(str(error)) from error


def connected_storage(
    session: Session, user_id: int, http: httpx.Client | None = None
) -> GoogleDrive:
    http = http or httpx.Client(timeout=60)
    return GoogleDrive(http, connected_tokens(session, user_id, http))


class Connector:
    """One provider per sign-in, so that access tokens are reused between requests."""

    def __init__(self, http: httpx.Client, user_id: int) -> None:
        self._http, self._user = http, user_id
        self._lock = threading.Lock()
        self._made: tuple[bytes, GoogleDrive] | None = None

    def __call__(self, session: Session) -> GoogleDrive:
        row = session.get(StorageConnection, self._user)
        with self._lock:
            if row and self._made and self._made[0] == row.refresh_token:
                return self._made[1]
            storage = connected_storage(session, self._user, self._http)
            assert row  # or connected_storage would have refused
            self._made = (row.refresh_token, storage)
            return storage
