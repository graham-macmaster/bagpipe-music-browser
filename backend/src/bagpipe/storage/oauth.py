"""Google sign-in for the app's own files: authorization code with PKCE."""

import base64
import hashlib
import threading
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

import httpx

from bagpipe.storage.base import AuthLapsed, Unreachable
from bagpipe.storage.config import GoogleClient

SCOPE = "https://www.googleapis.com/auth/drive.file"
_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN = "https://oauth2.googleapis.com/token"
_REVOKE = "https://oauth2.googleapis.com/revoke"
_EARLY = 60


def authorization_url(client: GoogleClient, redirect_uri: str, state: str, verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    query = {
        "client_id": client.client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
        "code_challenge_method": "S256",
    }
    return f"{_AUTHORIZE}?{urlencode(query)}"


def _token(http: httpx.Client, form: dict[str, str]) -> dict[str, Any]:
    try:
        response = http.post(_TOKEN, data=form)
        body = response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise Unreachable("cannot reach Google") from error
    if response.status_code == 429 or response.status_code >= 500:
        raise Unreachable("Google is not answering")
    if response.status_code != 200 or not isinstance(body, dict):
        raise AuthLapsed("Google refused the sign-in")
    return body


def _credentials(client: GoogleClient) -> dict[str, str]:
    return {"client_id": client.client_id, "client_secret": client.client_secret}


def exchange(
    http: httpx.Client, client: GoogleClient, code: str, redirect_uri: str, verifier: str
) -> str:
    """The lasting (refresh) token for a code Google sent back."""
    body = _token(
        http,
        {
            **_credentials(client),
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )
    token = body.get("refresh_token")
    if not isinstance(token, str):
        raise AuthLapsed("Google gave no lasting sign-in")
    return token


class Tokens:
    """Short-lived access tokens, renewed from the refresh token. Thread safe."""

    def __init__(
        self,
        http: httpx.Client,
        client: GoogleClient,
        refresh_token: str,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http, self._client, self._refresh = http, client, refresh_token
        self._clock = clock
        self._lock = threading.Lock()
        self._access: str | None = None
        self._until = 0.0

    def access(self) -> str:
        with self._lock:
            if self._access is None or self._clock() >= self._until:
                body = _token(
                    self._http,
                    {
                        **_credentials(self._client),
                        "grant_type": "refresh_token",
                        "refresh_token": self._refresh,
                    },
                )
                self._access = str(body["access_token"])
                self._until = self._clock() + float(body.get("expires_in", 0)) - _EARLY
            return self._access

    def forget(self) -> None:
        """Drop the access token, as when the provider has just refused it."""
        with self._lock:
            self._access = None


def revoke(http: httpx.Client, token: str) -> None:
    try:
        http.post(_REVOKE, data={"token": token}).raise_for_status()
    except httpx.HTTPError as error:
        raise Unreachable("cannot tell Google to forget the sign-in") from error
