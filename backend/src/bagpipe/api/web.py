"""Serve the built web app from the same port as the API."""

from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse, PlainTextResponse

DEFAULT_WEB_DIR = Path(__file__).parent.parent / "web"


def _file_in(folder: Path, relative: str) -> Path | None:
    try:
        path = (folder / relative).resolve()
        return path if path.is_relative_to(folder) and path.is_file() else None
    except (OSError, ValueError):
        return None


def add_web(app: FastAPI, web_dir: Path) -> None:
    """Register last: it answers every GET nothing else claimed."""
    folder = web_dir.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def web(path: str) -> Response:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "no such address")
        found = _file_in(folder, path)
        if found and found.name != "index.html":
            # Names under assets/ change with their contents.
            cache = "max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(found, headers={"Cache-Control": cache})
        index = folder / "index.html"
        if not index.is_file():
            return PlainTextResponse(
                "The web app has not been built. Run: cd frontend && npm install && npm run build",
                status_code=503,
            )
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
