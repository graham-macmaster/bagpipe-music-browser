"""Both providers must behave the same; Google is emulated over a mock transport."""

import hashlib
import itertools
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from bagpipe.storage.base import AuthLapsed, Full, Missing, Storage, StorageError, Unreachable
from bagpipe.storage.config import GoogleClient
from bagpipe.storage.fake import FakeStorage
from bagpipe.storage.google import GoogleDrive
from bagpipe.storage.oauth import Tokens


class Emulator:
    """Just enough of Drive v3 for the requests the provider makes."""

    def __init__(self) -> None:
        self.files: dict[str, dict[str, object]] = {}
        self.uploads: dict[str, tuple[str | None, dict[str, object]]] = {}
        self.broken: httpx.Response | Exception | None = None
        self.stale_tokens = 0
        self.issued = 0
        self.ids = itertools.count(1)

    def meta(self, file_id: str) -> dict[str, object]:
        row = self.files[file_id]
        found = {k: row[k] for k in ("id", "name", "modifiedTime", "trashed")}
        content = row.get("content")
        if isinstance(content, bytes):
            found["md5Checksum"] = hashlib.md5(content).hexdigest()
        return found

    def add(self, meta: dict[str, object], content: bytes | None) -> str:
        file_id = f"id{next(self.ids)}"
        parents = meta.get("parents") or ["root"]
        assert isinstance(parents, list)
        self.files[file_id] = {
            "id": file_id,
            "name": meta["name"],
            "parent": parents[0],
            "content": content,
            "trashed": False,
            "modifiedTime": datetime.now(UTC).isoformat(),
        }
        return file_id

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            self.issued += 1
            return httpx.Response(200, json={"access_token": f"a{self.issued}", "expires_in": 3600})
        if isinstance(self.broken, Exception):
            raise self.broken
        if self.broken:
            return self.broken
        if self.stale_tokens:
            self.stale_tokens -= 1
            return httpx.Response(401)
        assert request.headers["authorization"] == f"Bearer a{self.issued}"
        path, query = request.url.path, request.url.params
        if path.startswith("/session/"):
            file_id, meta = self.uploads.pop(path.removeprefix("/session/"))
            content = request.read()
            assert int(request.headers["content-length"]) == len(content)
            if file_id:
                self.files[file_id]["content"] = content
            else:
                file_id = self.add(meta, content)
            return httpx.Response(200, json=self.meta(file_id))
        if path.startswith("/upload/drive/v3/files"):
            target = path.removeprefix("/upload/drive/v3/files").strip("/") or None
            meta = json.loads(request.read())
            parent = (meta.get("parents") or ["root"])[0]
            if (target and target not in self.files) or (
                not target and parent != "root" and parent not in self.files
            ):
                return httpx.Response(404)
            key = str(len(self.uploads) + 1)
            self.uploads[key] = (target, meta)
            location = f"https://www.googleapis.com/session/{key}"
            return httpx.Response(200, headers={"Location": location})
        file_id = path.removeprefix("/drive/v3/files").strip("/")
        if not file_id and request.method == "POST":
            meta = json.loads(request.read())
            parent = (meta.get("parents") or ["root"])[0]
            if parent != "root" and parent not in self.files:
                return httpx.Response(404)
            return httpx.Response(200, json=self.meta(self.add(meta, None)))
        listing = re.fullmatch(r"'([^']*)' in parents and trashed = false", query.get("q", ""))
        if not file_id and listing:
            inside = [
                self.meta(i)
                for i, row in self.files.items()
                if (row["parent"], row["trashed"]) == (listing[1], False)
            ]
            start = int(query.get("pageToken", "0"))
            body: dict[str, object] = {"files": inside[start : start + 2]}
            if start + 2 < len(inside):
                body["nextPageToken"] = str(start + 2)
            return httpx.Response(200, json=body)
        searching = re.fullmatch(r"name contains '([^']*)' and trashed = false", query.get("q", ""))
        if not file_id and searching:
            found = [
                self.meta(i)
                for i, row in self.files.items()
                if str(row["name"]).startswith(searching[1]) and not row["trashed"]
            ]
            return httpx.Response(200, json={"files": found})
        if not file_id:
            match = re.fullmatch(
                r"name = '((?:\\.|[^'\\])*)' and '([^']*)' in parents and trashed = false",
                query["q"],
            )
            assert match, query["q"]
            name = re.sub(r"\\(.)", r"\1", match[1])
            found = [
                self.meta(i)
                for i, row in self.files.items()
                if (row["name"], row["parent"], row["trashed"]) == (name, match[2], False)
            ]
            return httpx.Response(200, json={"files": found})
        if file_id not in self.files:
            return httpx.Response(404)
        if request.method == "PATCH":
            self.files[file_id].update(json.loads(request.read()))
            return httpx.Response(200, json=self.meta(file_id))
        if request.method == "DELETE":
            del self.files[file_id]
            return httpx.Response(204)
        if query.get("alt") == "media":
            content = self.files[file_id]["content"]
            assert isinstance(content, bytes)
            return httpx.Response(200, content=content)
        return httpx.Response(200, json=self.meta(file_id))


def google(emulator: Emulator) -> GoogleDrive:
    http = httpx.Client(transport=httpx.MockTransport(emulator))
    return GoogleDrive(http, Tokens(http, GoogleClient("i", "s", None, None), "refresh"))


@pytest.fixture(params=["fake", "google"])
def provider(request: pytest.FixtureRequest, tmp_path: Path) -> tuple[Storage, object]:
    if request.param == "fake":
        fake = FakeStorage(tmp_path / "drive")
        return fake, fake.trash
    emulator = Emulator()

    def trash(file_id: str) -> None:
        emulator.files[file_id]["trashed"] = True

    return google(emulator), trash


def local(tmp_path: Path, content: bytes, name: str = "local") -> Path:
    path = tmp_path / name
    path.write_bytes(content)
    return path


def test_round_trip(provider: tuple[Storage, object], tmp_path: Path) -> None:
    storage, _ = provider
    folder = storage.create_folder("Music", None)
    uploaded = storage.upload(local(tmp_path, b"notes"), "a.pdf", folder)
    assert uploaded.md5 == hashlib.md5(b"notes").hexdigest()
    info = storage.info(uploaded.file_id)
    assert (info.name, info.md5) == ("a.pdf", uploaded.md5)
    assert info.modified.tzinfo
    storage.download(uploaded.file_id, tmp_path / "out")
    assert (tmp_path / "out").read_bytes() == b"notes"
    assert [f.file_id for f in storage.find("a.pdf", folder)] == [uploaded.file_id]
    assert [f.file_id for f in storage.find("Music", None)] == [folder]
    assert storage.find("a.pdf", None) == []


def test_replace_keeps_the_id(provider: tuple[Storage, object], tmp_path: Path) -> None:
    storage, _ = provider
    folder = storage.create_folder("Music", None)
    first = storage.upload(local(tmp_path, b"one"), "a", folder)
    second = storage.upload(local(tmp_path, b"two"), "a", folder, file_id=first.file_id)
    assert second.file_id == first.file_id
    storage.download(first.file_id, tmp_path / "out")
    assert (tmp_path / "out").read_bytes() == b"two"


@pytest.mark.parametrize("gone", ["trashed", "deleted"])
def test_gone_files_are_missing_and_replaced_by_new_ones(
    provider: tuple[Storage, object], tmp_path: Path, gone: str
) -> None:
    storage, trash = provider
    folder = storage.create_folder("Music", None)
    first = storage.upload(local(tmp_path, b"one"), "a", folder)
    if gone == "trashed":
        trash(first.file_id)  # type: ignore[operator]
    else:
        storage.delete(first.file_id)
    for call in (
        lambda: storage.info(first.file_id),
        lambda: storage.download(first.file_id, tmp_path / "out"),
    ):
        with pytest.raises(Missing):
            call()
    assert not (tmp_path / "out").exists()
    assert storage.find("a", folder) == []
    again = storage.upload(local(tmp_path, b"two"), "a", folder, file_id=first.file_id)
    assert again.file_id != first.file_id


def test_awkward_names_are_found(provider: tuple[Storage, object], tmp_path: Path) -> None:
    storage, _ = provider
    name = "Piper's \\ Choice"
    folder = storage.create_folder(name, None)
    assert [f.file_id for f in storage.find(name, None)] == [folder]


def test_list_returns_everything_in_the_folder(
    provider: tuple[Storage, object], tmp_path: Path
) -> None:
    storage, trash = provider
    folder = storage.create_folder("Music", None)
    ids = [storage.upload(local(tmp_path, b"x"), f"{n}", folder).file_id for n in range(5)]
    trash(ids[0])  # type: ignore[operator]
    assert sorted(f.file_id for f in storage.list(folder)) == sorted(ids[1:])


def test_trash_and_search(provider: tuple[Storage, object], tmp_path: Path) -> None:
    storage, _ = provider
    folder = storage.create_folder("Music", None)
    kept = storage.upload(local(tmp_path, b"x"), "library-1.json", folder).file_id
    gone = storage.upload(local(tmp_path, b"x"), "library-2.json", None).file_id
    storage.upload(local(tmp_path, b"x"), "other", folder)
    assert sorted(f.file_id for f in storage.search("library-")) == sorted([kept, gone])
    storage.trash(gone)
    assert [f.file_id for f in storage.search("library-")] == [kept]
    with pytest.raises(Missing):
        storage.info(gone)


def test_upload_to_the_top(provider: tuple[Storage, object], tmp_path: Path) -> None:
    storage, _ = provider
    uploaded = storage.upload(local(tmp_path, b"x"), "a", None)
    assert [f.file_id for f in storage.find("a", None)] == [uploaded.file_id]


def test_upload_into_a_missing_folder(provider: tuple[Storage, object], tmp_path: Path) -> None:
    storage, _ = provider
    with pytest.raises(Missing):
        storage.upload(local(tmp_path, b"x"), "a", "nowhere")


def _reason(name: str) -> httpx.Response:
    return httpx.Response(403, json={"error": {"errors": [{"reason": name}]}})


@pytest.mark.parametrize(
    "broken,error",
    [
        (httpx.Response(404), Missing),
        (httpx.Response(401), AuthLapsed),
        (_reason("storageQuotaExceeded"), Full),
        (_reason("userRateLimitExceeded"), Unreachable),
        (_reason("forbidden"), StorageError),
        (httpx.Response(429), Unreachable),
        (httpx.Response(503), Unreachable),
        (httpx.ConnectError("offline"), Unreachable),
        (httpx.Response(200, text="<html>"), Unreachable),
    ],
)
def test_http_errors_map(broken: httpx.Response | Exception, error: type[Exception]) -> None:
    emulator = Emulator()
    emulator.broken = broken
    with pytest.raises(error) as raised:
        google(emulator).info("x")
    assert raised.type is error


def test_a_stale_token_is_renewed_once(tmp_path: Path) -> None:
    emulator = Emulator()
    storage = google(emulator)
    folder = storage.create_folder("Music", None)
    emulator.stale_tokens = 1
    uploaded = storage.upload(local(tmp_path, b"x"), "a", folder)
    assert storage.info(uploaded.file_id).name == "a"
    assert emulator.issued == 2


def test_partial_download_leaves_no_file(tmp_path: Path) -> None:
    emulator = Emulator()
    storage = google(emulator)
    uploaded = storage.upload(local(tmp_path, b"x"), "a", storage.create_folder("m", None))

    def cut_off() -> object:
        yield b"half"
        raise httpx.ReadError("cut")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("alt") == "media":
            return httpx.Response(200, content=cut_off())  # type: ignore[arg-type]
        return emulator(request)

    storage._http = httpx.Client(transport=httpx.MockTransport(handler))
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(Unreachable):
        storage.download(uploaded.file_id, out / "file")
    assert list(out.iterdir()) == []


def test_fake_can_be_made_to_fail(tmp_path: Path) -> None:
    fake = FakeStorage(tmp_path / "drive")
    fake.fail_with = Full("no room")
    with pytest.raises(Full):
        fake.create_folder("x", None)


def test_a_file_in_a_shared_drive_can_be_fetched(tmp_path: Path) -> None:
    emulator = Emulator()
    storage = google(emulator)
    file_id = emulator.add({"name": "band.pdf"}, b"tunes")

    def shared(request: httpx.Request) -> httpx.Response:
        # Drive says there is no such file to a client that does not ask for shared drives.
        asks = request.url.params.get("supportsAllDrives") == "true"
        if request.url.path.endswith(file_id) and not asks:
            return httpx.Response(404)
        return emulator(request)

    storage._http = httpx.Client(transport=httpx.MockTransport(shared))
    storage.download(file_id, tmp_path / "band.pdf")
    assert (tmp_path / "band.pdf").read_bytes() == b"tunes"
