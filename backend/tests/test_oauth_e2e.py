"""The MCP SDK's own client signs in to a real server and uses a tool."""

import asyncio
import json
import socket
import threading
import time

import httpx
import pytest

if not hasattr(pytest.importorskip("mcp.client.auth"), "AuthorizationCodeResult"):
    pytest.skip("needs the mcp 2.x client", allow_module_level=True)

from tallied.config import get_settings
from tallied.oauth import clients
from tests.conftest import PASSWORD

CLIENT = "https://assistant.example/client.json"
BACK = "http://localhost:3118/callback"


@pytest.fixture
def server(monkeypatch):
    import uvicorn

    from tallied.api.app import create_app

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    monkeypatch.setenv("TALLIED_MCP_PUBLIC_URL", url)
    monkeypatch.setenv("TALLIED_BASE_URL", url)
    get_settings.cache_clear()
    doc = {
        "client_id": CLIENT,
        "client_name": "SDK",
        "redirect_uris": ["http://localhost/callback"],
    }
    monkeypatch.setattr(
        clients, "fetch", lambda client_id: clients.parse(client_id, json.dumps(doc).encode())
    )
    srv = uvicorn.Server(uvicorn.Config(create_app(), port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield url
    srv.should_exit = True
    thread.join(5)
    monkeypatch.undo()
    get_settings.cache_clear()


def test_sdk_client_signs_in(server):
    import httpx2
    from mcp import ClientSession
    from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared.auth import OAuthClientMetadata

    browser = httpx.Client(base_url=server, headers={"X-Tallied-Client": "web"})
    owner = {"username": "owner", "password": PASSWORD, "name": ""}
    assert browser.post("/api/auth/signup", json=owner).status_code == 201
    answer: dict[str, str] = {}

    class Memory:
        tokens = info = None

        async def get_tokens(self):
            return self.tokens

        async def set_tokens(self, tokens):
            self.tokens = tokens

        async def get_client_info(self):
            return self.info

        async def set_client_info(self, client_info):
            self.info = client_info

    async def open_browser(url: str) -> None:
        asked = dict(httpx.URL(url).params)
        body = {**asked, "decision": "allow", "scopes": ["read"]}
        r = await asyncio.to_thread(browser.post, "/api/oauth/authorize", json=body)
        assert r.status_code == 200, r.text
        answer.update(httpx.URL(r.json()["redirect"]).params)

    async def callback():
        return AuthorizationCodeResult(
            code=answer["code"], state=answer["state"], iss=answer["iss"]
        )

    async def run():
        auth = OAuthClientProvider(
            server_url=f"{server}/mcp",
            client_metadata=OAuthClientMetadata(client_name="SDK", redirect_uris=[BACK]),
            storage=Memory(),
            redirect_handler=open_browser,
            callback_handler=callback,
            client_metadata_url=CLIENT,
        )
        async with (
            httpx2.AsyncClient(auth=auth, timeout=20) as http,
            streamable_http_client(f"{server}/mcp", http_client=http) as streams,
            ClientSession(streams[0], streams[1]) as session,
        ):
            await session.initialize()
            tools = await session.list_tools()
            # More calls at once than there are threads for tools or API handlers.
            results = await asyncio.gather(
                *(session.call_tool("list_accounts", {}) for _ in range(60))
            )
            return len(tools.tools), results

    count, results = asyncio.run(asyncio.wait_for(run(), 60))
    assert count > 10
    assert not any(getattr(r, "is_error", False) for r in results)
