"""Settings kept outside the database: where they live, and the Google client."""

import json
import os
from dataclasses import dataclass
from pathlib import Path


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class GoogleClient:
    """The user's own Google Cloud project. The last two are for the file picker."""

    client_id: str
    client_secret: str
    api_key: str | None
    app_id: str | None


def config_dir() -> Path:
    return Path(os.environ.get("BAGPIPE_CONFIG_DIR") or Path.home() / ".config" / "bagpipe")


def google_client() -> GoogleClient | None:
    """None when Drive has not been set up."""
    path = config_dir() / "google.json"
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise ConfigError(f"{path} cannot be read") from error
    if not isinstance(found, dict):
        raise ConfigError(f"{path} must hold a JSON object")
    for name in ("client_id", "client_secret"):
        if not isinstance(found.get(name), str) or not found[name]:
            raise ConfigError(f"{path}: {name} is missing")
    return GoogleClient(
        found["client_id"],
        found["client_secret"],
        found.get("api_key") or None,
        str(found["app_id"]) if found.get("app_id") else None,
    )
