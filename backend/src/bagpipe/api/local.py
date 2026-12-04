"""Who may do what: only this computer spends, and only our own pages write."""

from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse

_LOOPBACK = ("127.0.0.1", "::1")
_SAFE = ("GET", "HEAD", "OPTIONS")


def here(request: Request) -> bool:
    """From a browser on this computer, addressed as such."""
    client = request.client.host if request.client else ""
    return client in _LOOPBACK and request.url.hostname in ("localhost", "127.0.0.1")


def require_here(request: Request) -> None:
    if not here(request):
        raise HTTPException(403, "do this on the computer running Bagpipe")


def add_origin_guard(app: FastAPI) -> None:
    """Refuse changes asked for by another site's page open in the same browser."""

    @app.middleware("http")
    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        origin = request.headers.get("origin")
        if (
            request.method not in _SAFE
            and origin is not None
            and urlsplit(origin).netloc != request.headers.get("host")
        ):
            return JSONResponse({"detail": "refused: another site asked"}, status_code=403)
        return await call_next(request)
