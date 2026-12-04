import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from bagpipe.storage.base import Unreachable
from bagpipe.storage.cache import Cache, default_cache


class Source:
    def __init__(self) -> None:
        self.fetched: list[str] = []

    def __call__(self, content: bytes) -> Callable[[Path], None]:
        def fetch(to: Path) -> None:
            self.fetched.append(content.decode())
            to.write_bytes(content)

        return fetch


def held(cache: Cache) -> list[bytes]:
    return sorted(p.read_bytes() for p in cache.directory.iterdir())


def aged(path: Path, seconds: int) -> None:
    then = time.time() - seconds
    os.utime(path, (then, then))


def test_a_hit_does_not_fetch(tmp_path: Path) -> None:
    cache, source = Cache(tmp_path / "c", 100), Source()
    first = cache.get("id", "m", source(b"one"))
    cache.done(first)
    assert cache.get("id", "m", source(b"one")).read_bytes() == b"one"
    assert source.fetched == ["one"]


def test_new_content_is_fetched_again(tmp_path: Path) -> None:
    cache, source = Cache(tmp_path / "c", 100), Source()
    cache.get("id", "m1", source(b"one"))
    assert cache.get("id", "m2", source(b"two")).read_bytes() == b"two"


def test_least_recently_used_goes_first(tmp_path: Path) -> None:
    cache, source = Cache(tmp_path / "c", 8), Source()
    a = cache.get("a", "m", source(b"aaaa"))
    b = cache.get("b", "m", source(b"bbbb"))
    aged(a, 100)
    aged(b, 50)
    cache.get("a", "m", source(b"aaaa"))  # now the newer of the two
    cache.get("c", "m", source(b"cccc"))
    assert held(cache) == [b"aaaa", b"cccc"]


def test_one_file_over_the_limit_is_still_served(tmp_path: Path) -> None:
    cache = Cache(tmp_path / "c", 2)
    assert cache.get("a", "m", Source()(b"long")).read_bytes() == b"long"


def test_limit_zero_keeps_nothing(tmp_path: Path) -> None:
    cache, source = Cache(tmp_path / "c", 0), Source()
    first = cache.get("a", "m", source(b"x"))
    second = cache.get("a", "m", source(b"x"))
    assert first != second
    cache.done(first)
    cache.done(second)
    assert held(cache) == []
    assert source.fetched == ["x", "x"]


def test_a_failed_fetch_leaves_nothing(tmp_path: Path) -> None:
    cache = Cache(tmp_path / "c", 100)

    def fetch(to: Path) -> None:
        to.write_bytes(b"half")
        raise Unreachable("cut")

    with pytest.raises(Unreachable):
        cache.get("a", "m", fetch)
    assert held(cache) == []


def test_two_askers_fetch_once(tmp_path: Path) -> None:
    cache = Cache(tmp_path / "c", 100)
    calls: list[int] = []

    def slow(to: Path) -> None:
        calls.append(1)
        time.sleep(0.05)
        to.write_bytes(b"x")

    threads = [threading.Thread(target=lambda: cache.get("a", "m", slow)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert calls == [1]


def test_folder_is_private(tmp_path: Path) -> None:
    cache = Cache(tmp_path / "c", 100)
    cache.get("a", "m", Source()(b"x"))
    assert cache.directory.stat().st_mode & 0o077 == 0


def test_settings_from_the_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BAGPIPE_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("BAGPIPE_CACHE_MB", "3")
    cache = default_cache()
    assert (cache.directory, cache.limit) == (tmp_path, 3 * 1024 * 1024)
    monkeypatch.delenv("BAGPIPE_CACHE_MB")
    assert default_cache().limit == 2048 * 1024 * 1024
