"""The passcode that protects the library on a home network, and its sessions."""

import hashlib
import hmac
import secrets
import threading
import unicodedata
from collections.abc import Callable

from sqlalchemy.orm import Session

from bagpipe.library.models import Access

SESSION_SECONDS = 90 * 24 * 3600
MIN_LENGTH = 6
_FREE_ATTEMPTS = 5
_FIRST_WAIT = 30.0
_LONGEST_WAIT = 900.0


def _hash(passcode: str, salt: bytes) -> bytes:
    # The same typed text can arrive composed or decomposed, depending on the device.
    text = unicodedata.normalize("NFC", passcode).encode("utf-8", "surrogatepass")
    return hashlib.scrypt(text, salt=salt, n=2**14, r=8, p=1)


def set_passcode(session: Session, user_id: int, passcode: str) -> None:
    """Replaces any earlier passcode, which also signs every device out."""
    if len(unicodedata.normalize("NFC", passcode)) < MIN_LENGTH or "\x00" in passcode:
        raise ValueError(f"a passcode needs at least {MIN_LENGTH} characters")
    access = session.get(Access, user_id)
    if access is None:
        access = Access(user_id=user_id)
        session.add(access)
    access.salt = secrets.token_bytes(16)
    access.passcode_hash = _hash(passcode, access.salt)
    access.secret = secrets.token_bytes(32)
    session.flush()


def has_passcode(session: Session, user_id: int) -> bool:
    return session.get(Access, user_id) is not None


def check_passcode(session: Session, user_id: int, passcode: str) -> bool:
    access = session.get(Access, user_id)
    if access is None:
        return False
    return hmac.compare_digest(_hash(passcode, access.salt), access.passcode_hash)


def _sign(access: Access, expiry: int) -> str:
    message = f"{access.user_id}.{expiry}".encode()
    return hmac.new(access.secret, message, hashlib.sha256).hexdigest()


def issue_token(session: Session, user_id: int, now: float) -> str:
    expiry = int(now) + SESSION_SECONDS
    return f"{expiry}.{_sign(session.get_one(Access, user_id), expiry)}"


def valid_token(session: Session, user_id: int, token: str, now: float) -> bool:
    access = session.get(Access, user_id)
    expiry, _, signature = token.partition(".")
    if access is None or not (expiry.isascii() and expiry.isdigit() and len(expiry) <= 12):
        return False
    genuine = hmac.compare_digest(_sign(access, int(expiry)).encode(), signature.encode())
    return genuine and now < int(expiry)


class Throttle:
    """Slows repeated wrong guesses from one client."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._clients: dict[str, tuple[int, float]] = {}  # attempts, blocked until

    def attempt(self, client: str) -> float:
        """0 if a guess may be checked now, which counts it; else seconds to wait.

        Counting before checking means parallel guesses cannot slip past.
        """
        with self._lock:
            now = self._clock()
            count, until = self._clients.get(client, (0, 0.0))
            if now < until:
                return until - now
            count += 1
            if count >= _FREE_ATTEMPTS:
                doublings = min(count - _FREE_ATTEMPTS, 10)
                until = now + min(_LONGEST_WAIT, _FIRST_WAIT * 2**doublings)
            self._clients[client] = (count, until)
            return 0.0

    def succeeded(self, client: str) -> None:
        with self._lock:
            self._clients.pop(client, None)
