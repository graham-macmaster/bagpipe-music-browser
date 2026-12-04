"""Encrypts the stored sign-in with a key kept in a file, not in the database."""

import os

from cryptography.fernet import Fernet, InvalidToken

from bagpipe.storage.config import config_dir


class VaultError(Exception):
    pass


def _key() -> Fernet:
    path = config_dir() / "key"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        # Created private from the start, and never over an existing key.
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(handle, "wb") as file:
            file.write(Fernet.generate_key())
    try:
        return Fernet(path.read_bytes())
    except ValueError as error:
        raise VaultError(f"{path} is damaged; delete it and connect again") from error


def seal(text: str) -> bytes:
    return _key().encrypt(text.encode())


def unseal(data: bytes) -> str:
    try:
        return _key().decrypt(data).decode()
    except InvalidToken as error:
        raise VaultError("the stored sign-in cannot be read; connect again") from error
