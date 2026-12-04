from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.jobs.support import World, make_world


@pytest.fixture
def world(fresh_database: str, tmp_path: Path) -> Iterator[World]:
    made = make_world(fresh_database, tmp_path)
    yield made
    made.engine.dispose()
