"""Live test of the hosted MCP server: the REAL ``mcp`` SDK, real HTTP, a fake Atlas backend.

The unit tests (test_mcp_server.py) call the tools directly, so they can't catch the things that live in the SDK's
hands: whether each caller's API key reaches the backend, whether the inbound guard sits in front of
the endpoint, and whether one agent's slow call holds up the others (it did — sync tools ran on the
event loop). This starts ``app.mcp_server`` in a subprocess with ``MCP_TRANSPORT=streamable-http`` against
a local fake backend that records the key on every request and answers after a delay.

Skipped unless the interpreter running pytest has the real ``mcp`` package (``pip install -r
requirements.txt``).
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

HERE = Path(__file__).resolve().parent
API_ROOT = HERE.parents[1]          # apps/api — where ``app.mcp_server`` is importable
BACKEND_DELAY = 1.5


def _has_real_mcp() -> bool:
    probe = "import mcp.server.fastmcp, sys; sys.exit(0 if hasattr(mcp.server.fastmcp.FastMCP, 'streamable_http_app') else 1)"
    return subprocess.run([sys.executable, "-c", probe], capture_output=True).returncode == 0


pytestmark = pytest.mark.skipif(not _has_real_mcp(), reason="real mcp SDK not installed (pip install -r requirements.txt)")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def backend():
    """A fake Atlas API: records (path, X-API-Key) per request; answers {"key_seen": …} after a delay."""
    seen: list = []

    class Handler(BaseHTTPRequestHandler):
        def _answer(self):
            time.sleep(BACKEND_DELAY)
            key = self.headers.get("X-API-Key")
            seen.append((self.path.split("?")[0], key))
            body = json.dumps({"key_seen": key}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_PATCH = _answer

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", _free_port()), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", seen
    srv.shutdown()


@pytest.fixture(scope="module")
def mcp_url(backend):
    backend_url, _ = backend
    port = _free_port()
    env = {**os.environ, "GPM_API_URL": backend_url, "MCP_TRANSPORT": "streamable-http", "PORT": str(port),
           "GPM_API_KEY": "", "GPM_OWNER": "", "GPM_REPO": "", "MCP_INBOUND_TOKEN": ""}
    proc = subprocess.Popen([sys.executable, "-m", "app.mcp_server"], env=env, cwd=API_ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}/mcp"
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            httpx.get(url, timeout=1)
            break
        except httpx.HTTPError:
            if proc.poll() is not None:
                pytest.fail("MCP server exited:\n" + proc.stdout.read().decode(errors="replace"))
            time.sleep(0.3)
    else:
        proc.kill()
        pytest.fail("MCP server did not start in 30s")
    yield url
    proc.terminate()
    proc.wait(timeout=10)


def _rpc(url: str, method: str, params: dict, key: str | None = "gpc_test") -> httpx.Response:
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "X-GPM-Owner": "o", "X-GPM-Repo": "r"}
    if key:
        headers["X-API-Key"] = key
    return httpx.post(url, headers=headers, timeout=30,
                      json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


def _result(resp: httpx.Response) -> dict:
    """The JSON-RPC result, from a JSON or an SSE (``data: …``) response body."""
    assert resp.status_code == 200, resp.text
    if resp.headers.get("content-type", "").startswith("text/event-stream"):
        data = [ln[5:].strip() for ln in resp.text.splitlines() if ln.startswith("data:")]
        msg = json.loads(data[-1])
    else:
        msg = resp.json()
    assert "error" not in msg, msg
    return msg["result"]


def _call(url: str, tool: str, args: dict, key: str) -> dict:
    res = _result(_rpc(url, "tools/call", {"name": tool, "arguments": args}, key=key))
    assert not res.get("isError"), res
    return json.loads(res["content"][0]["text"])


def test_request_without_a_credential_is_refused(mcp_url):
    assert _rpc(mcp_url, "tools/list", {}, key=None).status_code == 401


def test_tools_are_listed_with_their_parameters(mcp_url):
    tools = {t["name"]: t for t in _result(_rpc(mcp_url, "tools/list", {}))["tools"]}
    assert len(tools) > 100
    # Registered through the worker-thread wrapper, the schema still comes from the real signature.
    props = tools["list_document_comments"]["inputSchema"]["properties"]
    assert {"doc_id", "open_only", "workspace", "owner", "repo"} <= set(props)
    assert tools["list_document_comments"]["inputSchema"]["required"] == ["doc_id"]


def test_each_agent_acts_with_its_own_key(mcp_url, backend):
    _, seen = backend
    got = _call(mcp_url, "list_document_comments", {"doc_id": "d1"}, key="gpc_AGENT_C")
    assert got == {"key_seen": "gpc_AGENT_C"}
    assert ("/api/v1/repos/o/r/documents/d1/comments", "gpc_AGENT_C") in seen


def test_agents_calls_run_at_the_same_time(mcp_url):
    # Two calls that each wait BACKEND_DELAY on the backend: run one after the other they take ~2x.
    start = time.time()
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda k: _call(mcp_url, "list_my_claims", {}, key=k), ["gpc_AGENT_A", "gpc_AGENT_B"])
    elapsed = time.time() - start
    assert (a["key_seen"], b["key_seen"]) == ("gpc_AGENT_A", "gpc_AGENT_B")   # no key mix-up under load
    assert elapsed < BACKEND_DELAY * 1.8, f"calls were serialized ({elapsed:.1f}s)"
