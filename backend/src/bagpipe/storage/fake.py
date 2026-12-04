"""Storage in a local folder, standing in for a cloud provider in tests."""

import builtins
import hashlib
import json
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bagpipe.storage.base import Info, Missing, StorageError, Uploaded


class FakeStorage:
    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.fail_with: StorageError | None = None
        self.uploads = 0
        self.downloads = 0

    def _check(self) -> None:
        if self.fail_with:
            raise self.fail_with

    def _meta(self, file_id: str) -> dict[str, Any]:
        try:
            found: dict[str, Any] = json.loads((self.root / f"{file_id}.json").read_text())
        except FileNotFoundError:
            raise Missing(f"no file {file_id}") from None
        return found

    def _write(self, file_id: str, meta: dict[str, Any]) -> None:
        (self.root / f"{file_id}.json").write_text(json.dumps(meta))

    def _live(self, file_id: str) -> dict[str, Any]:
        """The file's details, unless it or a folder above it is trashed."""
        meta = self._meta(file_id)
        above = meta
        while True:
            if above["trashed"]:
                raise Missing(f"{file_id} is in the trash")
            if above["parent"] is None:
                return meta
            above = self._meta(above["parent"])

    def _add(self, name: str, parent: str | None) -> str:
        if parent is not None:
            self._live(parent)
        file_id = uuid.uuid4().hex
        self._write(file_id, {"name": name, "parent": parent, "trashed": False})
        return file_id

    def create_folder(self, name: str, parent: str | None) -> str:
        self._check()
        return self._add(name, parent)

    def upload(
        self, path: Path, name: str, parent: str | None, file_id: str | None = None
    ) -> Uploaded:
        self._check()
        if file_id:
            try:
                self._live(file_id)
            except Missing:
                file_id = None
        file_id = file_id or self._add(name, parent)
        shutil.copyfile(path, self.root / file_id)
        self.uploads += 1
        return Uploaded(file_id, self.info(file_id).md5)

    def find(self, name: str, parent: str | None) -> list[Info]:
        self._check()
        found = []
        for record in sorted(self.root.glob("*.json"), key=lambda p: p.stat().st_mtime_ns):
            meta = json.loads(record.read_text())
            if (meta["name"], meta["parent"]) == (name, parent):
                try:
                    found.append(self.info(record.stem))
                except Missing:
                    continue
        return found

    def list(self, parent: str) -> "builtins.list[Info]":
        self._check()
        found = []
        for record in self.root.glob("*.json"):
            if json.loads(record.read_text())["parent"] == parent:
                try:
                    found.append(self.info(record.stem))
                except Missing:
                    continue
        return found

    def search(self, prefix: str) -> "builtins.list[Info]":
        self._check()
        found = []
        for record in self.root.glob("*.json"):
            if json.loads(record.read_text())["name"].startswith(prefix):
                try:
                    found.append(self.info(record.stem))
                except Missing:
                    continue
        return found

    def info(self, file_id: str) -> Info:
        self._check()
        meta = self._live(file_id)
        content = self.root / file_id
        record = self.root / f"{file_id}.json"
        newest = content if content.is_file() else record
        md5 = hashlib.md5(content.read_bytes()).hexdigest() if content.is_file() else ""
        modified = datetime.fromtimestamp(newest.stat().st_mtime, UTC)
        return Info(file_id, meta["name"], md5, modified)

    def download(self, file_id: str, to: Path) -> None:
        self.info(file_id)
        shutil.copyfile(self.root / file_id, to)
        self.downloads += 1

    def delete(self, file_id: str) -> None:
        self._check()
        self._meta(file_id)
        (self.root / file_id).unlink(missing_ok=True)
        (self.root / f"{file_id}.json").unlink()

    def trash(self, file_id: str) -> None:
        """By the app, or by the user in their own storage."""
        self._write(file_id, {**self._meta(file_id), "trashed": True})
