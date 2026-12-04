"""Content hashes of local files."""

import hashlib
from pathlib import Path


def md5_of(path: Path) -> str:
    """As storage reports it; used to notice change, not for security."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "md5").hexdigest()


def sha256_of(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
