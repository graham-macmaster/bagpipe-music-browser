"""Checks, against the real provider, of what the design assumes about it."""

import json
import secrets
import tempfile
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from bagpipe.storage.base import Storage, StorageError
from bagpipe.storage.config import ConfigError, GoogleClient

_NAME = "bagpipe-check.txt"
_CONTENT = b"A file Bagpipe made to check Google Drive. It is safe to delete.\n"
Say = Callable[[str], None]


def _read(storage: Storage, file_id: str, folder: Path) -> bytes:
    target = folder / "read"
    storage.download(file_id, target)
    return target.read_bytes()


def check_reading(storage: Storage, *, wait: Callable[[], None], say: Say) -> bool:
    """Can a file the app made still be read after the user renames and moves it?"""
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        (folder / _NAME).write_bytes(_CONTENT)
        uploaded = storage.upload(folder / _NAME, _NAME, None)
        try:
            say(f'In Google Drive, rename "{_NAME}" (at the top of My Drive)')
            say("and move it into any folder of your own.")
            wait()
            try:
                found = storage.info(uploaded.file_id)
                same = _read(storage, uploaded.file_id, folder) == _CONTENT
            except StorageError as error:
                say(f"FAIL: cannot read the file any more: {error}")
                return False
            if not same:
                say("FAIL: the file read back differently")
                return False
            if found.name == _NAME:
                say("NOT PROVEN: the file was not renamed; run the check again")
                return False
            say(f'PASS: still readable under its new name, "{found.name}"')
            return True
        finally:
            try:
                storage.delete(uploaded.file_id)
            except StorageError as error:
                say(f"Could not remove the check file; delete it yourself: {error}")


_PAGE = """<!doctype html>
<meta charset="utf-8">
<title>Bagpipe picker check</title>
<p id="status">Choose any PDF or image of yours.</p>
<script>
  const settings = {settings};
  function show(text) {{ document.getElementById("status").textContent = text; }}
  // Not "open": inside an onload attribute that means document.open.
  function openPicker() {{
    gapi.load("picker", () => {{
      new google.picker.PickerBuilder()
        .addView(new google.picker.DocsView().setMimeTypes(
          "application/pdf,image/jpeg,image/png,image/heic"))
        .setOAuthToken(settings.token)
        .setDeveloperKey(settings.key)
        .setAppId(settings.app)
        .setOrigin(location.origin)
        .setCallback(async (data) => {{
          if (data.action !== "picked") return;
          await fetch(location.pathname, {{ method: "POST", body: data.docs[0].id }});
          show("Picked. Return to the terminal.");
        }})
        .build()
        .setVisible(true);
    }});
  }}
</script>
<script src="https://apis.google.com/js/api.js" onload="openPicker()"
  onerror="show('Could not load the picker from Google. Is something blocking it?')"></script>
"""


def serve_picker(
    client: GoogleClient,
    access_token: str,
    storage: Storage,
    *,
    port: int,
    say: Say,
    opened: Callable[[str], None],
) -> bool:
    """Serve Google's file picker once, to this computer, then read what was picked."""
    if not client.api_key or not client.app_id:
        raise ConfigError("the picker needs api_key and app_id in google.json")
    path = f"/{secrets.token_urlsafe(24)}"
    settings = {"token": access_token, "key": client.api_key, "app": client.app_id}
    # No "<" may appear inside a script element.
    page = _PAGE.format(settings=json.dumps(settings).replace("<", "\\u003c")).encode()
    picked: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def _ours(self) -> bool:
            # The Host check stops other web pages reaching this by DNS rebinding.
            address = f"localhost:{self.server.server_port}"  # type: ignore[attr-defined]
            if self.path == path and self.headers.get("Host") == address:
                return True
            self.send_error(404)
            return False

        def do_GET(self) -> None:
            if not self._ours():
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(page)

        def do_POST(self) -> None:
            if not self._ours():
                return
            length = min(int(self.headers.get("Content-Length") or 0), 500)
            picked.append(self.rfile.read(length).decode(errors="replace"))
            self.send_response(204)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            pass

    with HTTPServer(("127.0.0.1", port), Handler) as server:
        opened(f"http://localhost:{server.server_port}{path}")
        while not picked:
            server.handle_request()
    try:
        with tempfile.TemporaryDirectory() as temporary:
            name = storage.info(picked[0]).name
            size = len(_read(storage, picked[0], Path(temporary)))
    except StorageError as error:
        say(f"FAIL: the picked file cannot be read: {error}")
        return False
    say(f'PASS: read the picked file "{name}" ({size} bytes)')
    return True
