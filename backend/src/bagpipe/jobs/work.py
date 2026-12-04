"""Files a job needs while it runs. Anything here can be made again."""

import os
from pathlib import Path


def work_dir() -> Path:
    set_by_user = os.environ.get("BAGPIPE_WORK_DIR")
    path = Path(set_by_user) if set_by_user else Path.home() / ".local/share/bagpipe/work"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.chmod(0o700)
    return path


def job_dir(job_id: int) -> Path:
    """Also the folder the job's results are loaded from."""
    return work_dir() / "jobs" / str(job_id)


def staged(sha256: str, suffix: str) -> Path:
    """A file fetched to be looked at before it is added."""
    return work_dir() / "staged" / f"{sha256}{suffix}"
