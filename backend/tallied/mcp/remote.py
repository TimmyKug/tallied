"""The MCP server inside the web app, at /mcp, for assistants that signed in with OAuth.

Each request is checked against the assistant's own access token. Its tools then use the same
REST API as everyone else, called in-process as the user who approved the assistant and with
only the permissions they ticked; the token itself is never passed on.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from contextvars import ContextVar
from typing import Any

import anyio.from_thread
import httpx
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from tallied.db import get_sessionmaker
from tallied.mcp.server import Api, build, http_app
from tallied.oauth.grants import Identity, identify

# Set by us in the ASGI scope of in-process calls; nothing from the network can set it.
SCOPE_KEY = "tallied.assistant"

_identity: ContextVar[Identity] = ContextVar("tallied_assistant")


class _InProcess:
    """Stands in for `httpx.Client`: called from a tool's worker thread, answered by our app."""

    def __init__(self, app: ASGIApp):
        self.app = app

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        return anyio.from_thread.run(self._send, _identity.get(), method, path, kwargs)

    async def _send(
        self, identity: Identity, method: str, path: str, kwargs: dict[str, Any]
    ) -> httpx.Response:
        async def app(scope: Scope, receive: Receive, send: Send) -> None:
            await self.app({**scope, SCOPE_KEY: identity}, receive, send)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://tallied.internal",
            headers={"X-Tallied-Client": "mcp"},
        ) as client:
            return await client.request(method, path, **kwargs)


class _InProcessApi(Api):
    def __init__(self, app: ASGIApp):
        self.client = _InProcess(app)


def _identify(token: str, resource: str) -> Identity | None:
    with get_sessionmaker()() as db:
        return identify(db, token, resource)


class RemoteMcp:
    """ASGI endpoint for /mcp. `lifespan` must be running while it serves."""

    def __init__(self, app: ASGIApp, *, public_url: str, resource: str, metadata_path: str):
        self.resource = resource
        self.challenge = f'Bearer resource_metadata="{public_url}{metadata_path}"'
        self.mcp_app = http_app(build(_InProcessApi(app)))

    @contextlib.asynccontextmanager
    async def lifespan(self) -> AsyncIterator[None]:
        async with self.mcp_app.router.lifespan_context(self.mcp_app):
            yield

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = await self._refuse(scope)
        if isinstance(response, Response):
            await response(scope, receive, send)
            return
        reset = _identity.set(response)
        try:
            await self.mcp_app(scope, receive, send)
        finally:
            _identity.reset(reset)

    async def _refuse(self, scope: Scope) -> Identity | Response:
        auth = next((v for k, v in scope["headers"] if k == b"authorization"), b"").decode("latin1")
        has_token = auth.lower().startswith("bearer ")
        identity = (
            await run_in_threadpool(_identify, auth[7:].strip(), self.resource)
            if has_token
            else None
        )
        if identity is None:
            error = ', error="invalid_token"' if has_token else ""
            return JSONResponse(
                {"error": "invalid_token" if has_token else "login required"},
                401,
                headers={"WWW-Authenticate": self.challenge + error},
            )
        if scope["method"] != "POST":  # no server-initiated messages, no sessions to end
            return JSONResponse({"error": "use POST"}, 405, headers={"Allow": "POST"})
        return identity
