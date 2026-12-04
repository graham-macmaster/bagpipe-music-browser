import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from bagpipe.storage import oauth
from bagpipe.storage.base import AuthLapsed, Unreachable
from bagpipe.storage.config import GoogleClient

CLIENT = GoogleClient("id", "secret", None, None)


def http(handler: object) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def form(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}


def test_authorization_asks_only_for_own_files_with_pkce() -> None:
    url = oauth.authorization_url(CLIENT, "http://localhost:8000/cb", "st", "v" * 43)
    query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    digest = hashlib.sha256(b"v" * 43).digest()
    assert query["scope"] == "https://www.googleapis.com/auth/drive.file"
    assert query["access_type"] == "offline"
    assert query["prompt"] == "consent"
    assert query["code_challenge_method"] == "S256"
    assert query["code_challenge"] == base64.urlsafe_b64encode(digest).decode().rstrip("=")
    assert (query["state"], query["client_id"]) == ("st", "id")
    assert "secret" not in url


def test_exchange_returns_the_refresh_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        sent = form(request)
        assert (sent["code"], sent["code_verifier"], sent["client_secret"]) == ("c", "v", "secret")
        return httpx.Response(200, json={"refresh_token": "r", "access_token": "a"})

    assert oauth.exchange(http(handler), CLIENT, "c", "http://localhost/cb", "v") == "r"


def test_exchange_without_a_refresh_token_fails() -> None:
    client = http(lambda request: httpx.Response(200, json={"access_token": "a"}))
    with pytest.raises(AuthLapsed):
        oauth.exchange(client, CLIENT, "c", "http://localhost/cb", "v")


def test_access_token_is_reused_until_nearly_expired() -> None:
    calls: list[int] = []
    now = [0.0]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json={"access_token": f"a{len(calls)}", "expires_in": 3600})

    tokens = oauth.Tokens(http(handler), CLIENT, "r", clock=lambda: now[0])
    assert (tokens.access(), tokens.access()) == ("a1", "a1")
    now[0] = 3541
    assert tokens.access() == "a2"
    tokens.forget()
    assert tokens.access() == "a3"


def test_revoked_sign_in_is_lapsed() -> None:
    client = http(lambda request: httpx.Response(400, json={"error": "invalid_grant"}))
    with pytest.raises(AuthLapsed):
        oauth.Tokens(client, CLIENT, "r").access()


@pytest.mark.parametrize(
    "answer",
    [httpx.Response(500), httpx.Response(429), httpx.Response(200, text="<html>")],
)
def test_trouble_at_google_is_unreachable_not_lapsed(answer: httpx.Response) -> None:
    with pytest.raises(Unreachable):
        oauth.Tokens(http(lambda request: answer), CLIENT, "r").access()


def test_no_network_is_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    with pytest.raises(Unreachable):
        oauth.Tokens(http(handler), CLIENT, "r").access()
