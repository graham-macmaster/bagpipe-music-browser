import json
from pathlib import Path

import pytest

from bagpipe.cli import main
from tests.storage.outputs import make_library


def test_restore_from_a_file(
    fresh_database: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    library = make_library(fresh_database, tmp_path)
    library.engine.dispose()
    from bagpipe.library.backup import export

    with library.session() as session:
        data = export(session, library.user_id)
    (tmp_path / "b.json").write_text(json.dumps(data))
    assert main(["restore", "--file", str(tmp_path / "b.json")]) == 2
    assert "empty library" in capsys.readouterr().err
    library.engine.dispose()


def test_backup_without_a_connection_says_so(
    fresh_database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["drive", "backup"]) == 2
    assert "set up" in capsys.readouterr().err
    assert main(["restore"]) == 2
