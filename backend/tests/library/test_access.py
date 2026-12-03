import unicodedata
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy.orm import Session

from bagpipe.cli import main
from bagpipe.library.access import (
    SESSION_SECONDS,
    Throttle,
    check_passcode,
    has_passcode,
    issue_token,
    set_passcode,
    valid_token,
)
from bagpipe.library.models import Access

NOW = 1_800_000_000.0


def test_passcode_is_not_stored_readably(session: Session, user_id: int) -> None:
    assert not has_passcode(session, user_id)
    set_passcode(session, user_id, "drones and chanter")
    row = session.get_one(Access, user_id)
    assert b"drones" not in row.passcode_hash + row.salt + row.secret
    assert check_passcode(session, user_id, "drones and chanter")
    assert not check_passcode(session, user_id, "drones and chanted")


def test_no_passcode_set_admits_nothing(session: Session, user_id: int) -> None:
    assert not check_passcode(session, user_id, "")
    assert not valid_token(session, user_id, "1.ab", NOW)


@pytest.mark.parametrize("passcode", ["", "12345", "a\x00bcdefg"])
def test_unusable_passcodes_are_refused(session: Session, user_id: int, passcode: str) -> None:
    with pytest.raises(ValueError):
        set_passcode(session, user_id, passcode)


def test_spaces_and_accents_survive(session: Session, user_id: int) -> None:
    passcode = " pib mhòr "
    set_passcode(session, user_id, unicodedata.normalize("NFC", passcode))
    assert check_passcode(session, user_id, unicodedata.normalize("NFD", passcode))
    assert not check_passcode(session, user_id, passcode.strip())


def test_changing_the_passcode_ends_old_sessions(session: Session, user_id: int) -> None:
    set_passcode(session, user_id, "first one")
    token = issue_token(session, user_id, NOW)
    assert valid_token(session, user_id, token, NOW)
    set_passcode(session, user_id, "first one")
    assert not valid_token(session, user_id, token, NOW)


@pytest.mark.parametrize(
    "token", ["", "x", "1.2.3", "9999999999.00", "-1.ab", "9999999999.é", "1e12.ab"]
)
def test_forged_or_broken_tokens_are_refused(session: Session, user_id: int, token: str) -> None:
    set_passcode(session, user_id, "first one")
    assert not valid_token(session, user_id, token, NOW)


def test_tokens_expire_after_90_days(session: Session, user_id: int) -> None:
    set_passcode(session, user_id, "first one")
    token = issue_token(session, user_id, NOW)
    assert SESSION_SECONDS == 90 * 24 * 3600
    assert valid_token(session, user_id, token, NOW + SESSION_SECONDS - 1)
    assert not valid_token(session, user_id, token, NOW + SESSION_SECONDS + 1)
    expiry, signature = token.split(".")
    assert not valid_token(session, user_id, f"{int(expiry) + 99}.{signature}", NOW)


def test_throttle_waits_after_five_and_doubles() -> None:
    now = [0.0]
    throttle = Throttle(lambda: now[0])
    assert [throttle.attempt("a") for _ in range(5)] == [0, 0, 0, 0, 0]
    assert throttle.attempt("a") == 30
    assert throttle.attempt("b") == 0
    for wait in (30, 60, 120, 240, 480, 900, 900):
        assert throttle.attempt("a") == wait
        now[0] += wait
        assert throttle.attempt("a") == 0
    throttle.succeeded("a")
    assert throttle.attempt("a") == 0


def test_parallel_attempts_cannot_pass_the_throttle() -> None:
    throttle = Throttle(lambda: 0.0)
    with ThreadPoolExecutor(50) as pool:
        waits = list(pool.map(throttle.attempt, ["a"] * 200))
    assert waits.count(0) == 5


@pytest.mark.parametrize(
    "typed,status",
    [(["secret one", "secret one"], 0), (["secret one", "secret two"], 2), (["abc", "abc"], 2)],
)
def test_passcode_command(
    fresh_database: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    typed: list[str],
    status: int,
) -> None:
    answers = iter(typed)
    monkeypatch.setattr("getpass.getpass", lambda prompt: next(answers))
    assert main(["passcode"]) == status
    output = capsys.readouterr()
    assert "secret" not in output.out + output.err
