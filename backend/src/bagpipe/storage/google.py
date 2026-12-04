"""Google Drive v3 over plain HTTPS, limited to the app's own and picked files."""

import builtins
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from bagpipe.storage.base import (
    AuthLapsed,
    Full,
    Info,
    Missing,
    StorageError,
    Unreachable,
    Uploaded,
)
from bagpipe.storage.oauth import Tokens

_FILES = "https://www.googleapis.com/drive/v3/files"
_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
_FOLDER = "application/vnd.google-apps.folder"
_FIELDS = "id,name,md5Checksum,modifiedTime,trashed"
_CHUNK = 1 << 20
_BUSY = ("rateLimitExceeded", "userRateLimitExceeded")
# Without this, Drive denies that a picked file in a shared drive exists.
_SHARED = {"supportsAllDrives": "true"}


def _url(file_id: str) -> str:
    return f"{_FILES}/{quote(file_id, safe='')}"


def _quoted(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _chunks(path: Path) -> Iterator[bytes]:
    with path.open("rb") as file:
        while chunk := file.read(_CHUNK):
            yield chunk


@contextmanager
def _network() -> Iterator[None]:
    try:
        yield
    except httpx.HTTPError as error:
        raise Unreachable("cannot reach Google Drive") from error


def _check(response: httpx.Response) -> None:
    status = response.status_code
    if status < 300:
        return
    if status == 404:
        raise Missing("Google Drive has no such file")
    if status == 401:
        raise AuthLapsed("Google Drive refused the sign-in")
    if status == 429 or status >= 500:
        raise Unreachable("Google Drive is not answering")
    try:
        response.read()
        reason = response.json()["error"]["errors"][0]["reason"]
    except (ValueError, KeyError, IndexError, TypeError):
        reason = ""
    if reason == "storageQuotaExceeded":
        raise Full("your Google Drive is full")
    if reason in _BUSY:
        raise Unreachable("Google Drive is busy")
    raise StorageError(f"Google Drive refused the request ({status} {reason})".rstrip())


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError as error:
        # Such as the sign-in page of a hotel network.
        raise Unreachable("the answer was not from Google Drive") from error
    if not isinstance(body, dict):
        raise Unreachable("the answer was not from Google Drive")
    return body


def _info(found: dict[str, Any]) -> Info:
    return Info(
        found["id"],
        found["name"],
        found.get("md5Checksum", ""),
        datetime.fromisoformat(found["modifiedTime"]),
    )


class GoogleDrive:
    def __init__(self, http: httpx.Client, tokens: Tokens) -> None:
        self._http, self._tokens = http, tokens

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        return {**(extra or {}), "Authorization": f"Bearer {self._tokens.access()}"}

    def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        extra = kwargs.pop("headers", None)
        content = kwargs.pop("path", None)
        for attempt in (1, 2):
            with _network():
                response = self._http.request(
                    method,
                    url,
                    headers=self._headers(extra),
                    content=_chunks(content) if content else None,
                    **kwargs,
                )
            if response.status_code != 401 or attempt == 2:
                break
            self._tokens.forget()
        _check(response)
        return response

    def create_folder(self, name: str, parent: str | None) -> str:
        body = {"name": name, "mimeType": _FOLDER, "parents": [parent or "root"]}
        response = self._send("POST", _FILES, json=body, params={"fields": "id"})
        return str(_json(response)["id"])

    def upload(
        self, path: Path, name: str, parent: str | None, file_id: str | None = None
    ) -> Uploaded:
        if file_id:
            try:
                self.info(file_id)
            except Missing:
                file_id = None
        started = self._send(
            "PATCH" if file_id else "POST",
            f"{_UPLOAD}/{quote(file_id, safe='')}" if file_id else _UPLOAD,
            params={"uploadType": "resumable", "fields": "id,md5Checksum"},
            json={"name": name} if file_id else {"name": name, "parents": [parent or "root"]},
        )
        location = started.headers.get("location", "")
        if not location.startswith("https://www.googleapis.com/"):
            raise Unreachable("Google Drive did not start the upload")
        done = self._send(
            "PUT", location, headers={"Content-Length": str(path.stat().st_size)}, path=path
        )
        found = _json(done)
        return Uploaded(found["id"], found["md5Checksum"])

    def find(self, name: str, parent: str | None) -> list[Info]:
        query = (
            f"name = {_quoted(name)} and {_quoted(parent or 'root')} in parents and trashed = false"
        )
        params = {"q": query, "fields": f"files({_FIELDS})", "orderBy": "createdTime"}
        return [_info(f) for f in _json(self._send("GET", _FILES, params=params))["files"]]

    def _query(self, query: str) -> "builtins.list[Info]":
        found: builtins.list[Info] = []
        params = {"q": query, "fields": f"nextPageToken,files({_FIELDS})", "pageSize": "1000"}
        while True:
            page = _json(self._send("GET", _FILES, params=params))
            found += [_info(f) for f in page["files"]]
            if not page.get("nextPageToken"):
                return found
            params["pageToken"] = page["nextPageToken"]

    def list(self, parent: str) -> "builtins.list[Info]":
        return self._query(f"{_quoted(parent)} in parents and trashed = false")

    def search(self, prefix: str) -> "builtins.list[Info]":
        # Under drive.file this sees only the app's own and picked files.
        found = self._query(f"name contains {_quoted(prefix)} and trashed = false")
        return [f for f in found if f.name.startswith(prefix)]

    def trash(self, file_id: str) -> None:
        self._send("PATCH", _url(file_id), json={"trashed": True})

    def info(self, file_id: str) -> Info:
        found = _json(self._send("GET", _url(file_id), params={"fields": _FIELDS, **_SHARED}))
        if found.get("trashed"):
            raise Missing(f"{found.get('name')} is in the Google Drive trash")
        return _info(found)

    def download(self, file_id: str, to: Path) -> None:
        self.info(file_id)  # Drive still hands out trashed files by id.
        handle, temporary = tempfile.mkstemp(dir=to.parent, suffix=".part")
        os.close(handle)
        part = Path(temporary)
        try:
            with (
                _network(),
                self._http.stream(
                    "GET",
                    _url(file_id),
                    params={"alt": "media", **_SHARED},
                    headers=self._headers(),
                ) as response,
            ):
                _check(response)
                with part.open("wb") as file:
                    for chunk in response.iter_bytes():
                        file.write(chunk)
            part.replace(to)
        finally:
            part.unlink(missing_ok=True)

    def delete(self, file_id: str) -> None:
        self._send("DELETE", _url(file_id))
