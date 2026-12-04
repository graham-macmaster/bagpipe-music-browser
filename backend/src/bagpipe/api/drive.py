"""Connecting the user's Drive. Only the computer running the server may do it."""

import logging
import secrets
import threading
import time

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from bagpipe.library.models import StorageConnection
from bagpipe.storage import oauth
from bagpipe.storage.base import StorageError
from bagpipe.storage.config import GoogleClient, google_client
from bagpipe.storage.vault import VaultError, seal, unseal

CALLBACK = "/api/drive/callback"
_COOKIE = "bagpipe_connect"
_PENDING_SECONDS = 600
_LOOPBACK = ("127.0.0.1", "::1")
_clock = time.time
_log = logging.getLogger(__name__)


class DriveState(BaseModel):
    configured: bool
    connected: bool
    can_manage: bool


class Authorize(BaseModel):
    url: str


def _here(request: Request) -> bool:
    """From a browser on this computer, addressed as such."""
    client = request.client.host if request.client else ""
    return client in _LOOPBACK and request.url.hostname in ("localhost", "127.0.0.1")


def add_drive(app: FastAPI, engine: Engine, user_id: int, http: httpx.Client) -> None:
    # state -> (PKCE verifier, redirect address, expiry). One use each.
    pending: dict[str, tuple[str, str, float]] = {}
    lock = threading.Lock()

    def require_here(request: Request) -> None:
        if not _here(request):
            raise HTTPException(403, "connect on the computer running Bagpipe")

    def configured() -> GoogleClient:
        client = google_client()
        if client is None:
            raise HTTPException(409, "Google Drive is not set up; see the README")
        return client

    @app.get("/api/drive")
    def state(request: Request) -> DriveState:
        with Session(engine) as session:
            connected = session.get(StorageConnection, user_id) is not None
        return DriveState(
            configured=google_client() is not None,
            connected=connected,
            can_manage=_here(request),
        )

    @app.post("/api/drive/connect")
    def connect(request: Request, response: Response) -> Authorize:
        require_here(request)
        client = configured()
        port = request.url.port or 80
        if request.url.hostname != "localhost":
            # Google returns to localhost, which would not have this browser's cookie.
            raise HTTPException(409, f"open http://localhost:{port} to connect")
        redirect = f"http://localhost:{port}{CALLBACK}"
        key, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        with lock:
            now = _clock()
            for old in [k for k, (_, _, until) in pending.items() if until <= now]:
                del pending[old]
            pending[key] = (verifier, redirect, now + _PENDING_SECONDS)
        # Lax, so that it comes back with Google's redirect.
        response.set_cookie(_COOKIE, key, max_age=_PENDING_SECONDS, httponly=True, samesite="lax")
        return Authorize(url=oauth.authorization_url(client, redirect, key, verifier))

    @app.get(CALLBACK)
    def callback(request: Request, state: str = "", code: str = "") -> RedirectResponse:
        """Not behind the passcode, whose cookie Google's redirect does not carry."""
        failed = RedirectResponse("/?drive=failed", status_code=303)
        started = secrets.compare_digest(request.cookies.get(_COOKIE, "").encode(), state.encode())
        if not (_here(request) and state and started):
            return failed
        with lock:
            found = pending.pop(state, None)
        client = google_client()
        if found is None or client is None or not code or found[2] <= _clock():
            return failed
        try:
            token = oauth.exchange(http, client, code, found[1], found[0])
            sealed = seal(token)
        except (StorageError, VaultError) as error:
            _log.warning("connecting Drive failed: %s", error)
            return failed
        with Session(engine) as session, session.begin():
            row = session.get(StorageConnection, user_id)
            if row:
                session.delete(row)
                session.flush()
            session.add(StorageConnection(user_id=user_id, provider="google", refresh_token=sealed))
        done = RedirectResponse("/?drive=connected", status_code=303)
        done.delete_cookie(_COOKIE, httponly=True, samesite="lax")
        return done

    @app.delete("/api/drive", status_code=204)
    def disconnect(request: Request) -> Response:
        require_here(request)
        with Session(engine) as session, session.begin():
            row = session.get(StorageConnection, user_id)
            sealed = row.refresh_token if row else None
            if row:
                session.delete(row)
        client = google_client()
        if sealed and client:
            try:
                oauth.revoke(http, unseal(sealed))
            except (StorageError, VaultError) as error:
                _log.warning("disconnected, but Google was not told: %s", error)
        return Response(status_code=204)
