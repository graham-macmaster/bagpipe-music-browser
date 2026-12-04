"""The user's connected storage, ready to use."""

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
