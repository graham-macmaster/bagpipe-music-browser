"""Passcode sessions, used when the server is open to the home network."""

import math
import time
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from bagpipe.api.drive import CALLBACK
from bagpipe.library import access

COOKIE = "bagpipe_session"
# Everything else is the app's own files, which hold nothing from the library.
PROTECTED = ("/api", "/docs", "/redoc", "/openapi")
_OPEN = "/api/session"
# The Drive callback guards itself: see api/drive.py.
_UNGUARDED = (_OPEN, CALLBACK)


class SignIn(BaseModel):
    passcode: str = Field(max_length=200)


class SessionState(BaseModel):
    required: bool
    signed_in: bool


def add_auth(app: FastAPI, engine: Engine, user_id: int, *, required: bool) -> None:
    throttle = access.Throttle(time.monotonic)

    def signed_in(request: Request) -> bool:
        token = request.cookies.get(COOKIE, "")
        with Session(engine) as session:
            return access.valid_token(session, user_id, token, time.time())

    @app.middleware("http")
    async def protect(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.scope["path"]
        guarded = required and path.startswith(PROTECTED) and path not in _UNGUARDED
        if guarded and not await run_in_threadpool(signed_in, request):
            return JSONResponse({"detail": "passcode needed"}, status_code=401)
        return await call_next(request)

    @app.get(_OPEN)
    def state(request: Request) -> SessionState:
        return SessionState(required=required, signed_in=not required or signed_in(request))

    @app.post(_OPEN, status_code=204)
    def sign_in(request: Request, body: SignIn) -> Response:
        client = request.client.host if request.client else ""
        if wait := throttle.attempt(client):
            seconds = math.ceil(wait)
            raise HTTPException(
                429, "too many wrong passcodes", headers={"Retry-After": str(seconds)}
            )
        with Session(engine) as session:
            if not access.check_passcode(session, user_id, body.passcode):
                raise HTTPException(401, "wrong passcode")
            token = access.issue_token(session, user_id, time.time())
        throttle.succeeded(client)
        response = Response(status_code=204)
        # Not marked Secure: the home network connection is plain HTTP.
        response.set_cookie(
            COOKIE, token, max_age=access.SESSION_SECONDS, httponly=True, samesite="strict"
        )
        return response

    @app.delete(_OPEN, status_code=204)
    def sign_out() -> Response:
        response = Response(status_code=204)
        response.delete_cookie(COOKIE, httponly=True, samesite="strict")
        return response
