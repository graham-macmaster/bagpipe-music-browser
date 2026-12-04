"""The picker check page over a stand-in for Drive, for the browser test.

    uv run python -m tests.picker_server

Prints the page's address, then the result once something has been picked.
"""

import tempfile
from pathlib import Path

from bagpipe.storage.check import serve_picker
from bagpipe.storage.config import GoogleClient
from bagpipe.storage.fake import FakeStorage


def main() -> None:
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        fake = FakeStorage(folder / "drive")
        (folder / "mine.pdf").write_bytes(b"music")
        picked = fake.upload(folder / "mine.pdf", "mine.pdf", None).file_id
        print(picked, flush=True)
        serve_picker(
            GoogleClient("i", "s", "key", "123"),
            "token",
            fake,
            port=0,
            say=lambda line: print(line, flush=True),
            opened=lambda url: print(url, flush=True),
        )


if __name__ == "__main__":
    main()
