"""LiteLLM proxy transport for the LLM seams (atlas #490/#492).

Flag off → direct provider call (unchanged). Flag on → route via the proxy (base_url/api_base +
proxy key + attribution tags). Proxy error → fall back to the direct call so AI never breaks.
"""

import types

import pytest

from app.core.config import settings
from app.services import llm, llm_router


# ── Anthropic seam (llm.call_llm) ──────────────────────────────────────────

class _Resp:
    def __init__(self, text):
        self.content = [types.SimpleNamespace(type="text", text=text)]


class APIConnectionError(Exception):
    """Proxy-unreachable — name matches llm_proxy.is_connection_error → fallback allowed
    (mirrors anthropic.APIConnectionError / httpx.ConnectError)."""


class _StatusErr(Exception):
    """Proxy responded with an HTTP status (e.g. 429 budget) → must NOT fall back."""
    status_code = 429


def _fake_anthropic(monkeypatch, *, proxy_raises=None):
    """Patch anthropic.Anthropic; record each client's init kwargs + create kwargs.
    ``proxy_raises`` is an exception instance the proxy client's create() raises."""
    inits, creates = [], []
    import anthropic

    class _Msgs:
        def __init__(self, is_proxy):
            self._is_proxy = is_proxy
        def create(self, **kw):
            creates.append(kw)
            if self._is_proxy and proxy_raises is not None:
                raise proxy_raises
            return _Resp("hi")

    class _Client:
        def __init__(self, **kw):
            inits.append(kw)
            self.messages = _Msgs(is_proxy="base_url" in kw)

    monkeypatch.setattr(anthropic, "Anthropic", _Client)
    return inits, creates


@pytest.fixture(autouse=True)
def _enable(monkeypatch):
    monkeypatch.setattr(settings, "SPEC_EXTRACTION_ENABLED", True)


def _proxy_on(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROXY_ENABLED", True)
    monkeypatch.setattr(settings, "LLM_PROXY_URL", "http://proxy:4000")
    monkeypatch.setattr(settings, "LLM_PROXY_API_KEY", "sk-proxy")


def test_call_llm_direct_when_flag_off(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROXY_ENABLED", False)
    inits, _ = _fake_anthropic(monkeypatch)
    assert llm.call_llm("s", "u", api_key="sk-ws") == "hi"
    assert inits[0]["api_key"] == "sk-ws" and "base_url" not in inits[0]


def test_call_llm_via_proxy_when_flag_on(monkeypatch):
    _proxy_on(monkeypatch)
    inits, creates = _fake_anthropic(monkeypatch)
    assert llm.call_llm("s", "u", api_key="sk-ws", stage="spec-extraction", workspace_slug="acme") == "hi"
    assert inits[0]["api_key"] == "sk-proxy"
    assert inits[0]["base_url"] == "http://proxy:4000/anthropic"
    assert creates[0]["extra_headers"] == {"x-litellm-tags": "stage:spec-extraction,ws:acme"}


def test_call_llm_uses_workspace_virtual_key_from_context(monkeypatch):
    _proxy_on(monkeypatch)
    from app.services import llm_proxy
    llm_proxy.set_workspace_context("acme", "sk-ws-vkey")
    try:
        inits, creates = _fake_anthropic(monkeypatch)
        assert llm.call_llm("s", "u", api_key="sk-ws", stage="spec-writer") == "hi"
        assert inits[0]["api_key"] == "sk-ws-vkey"                       # the workspace's key, not master
        assert creates[0]["extra_headers"]["x-litellm-tags"] == "stage:spec-writer,ws:acme"  # ws from ctx
    finally:
        llm_proxy.clear_workspace_context()


def test_call_llm_falls_back_only_on_connection_error(monkeypatch):
    _proxy_on(monkeypatch)
    inits, _ = _fake_anthropic(monkeypatch, proxy_raises=APIConnectionError("unreachable"))
    assert llm.call_llm("s", "u", api_key="sk-ws") == "hi"
    assert "base_url" in inits[0]                                   # proxy attempt
    assert inits[1]["api_key"] == "sk-ws" and "base_url" not in inits[1]  # direct fallback


def test_call_llm_does_not_bypass_on_budget_429(monkeypatch):
    _proxy_on(monkeypatch)
    inits, _ = _fake_anthropic(monkeypatch, proxy_raises=_StatusErr("budget exceeded"))
    assert llm.call_llm("s", "u", api_key="sk-ws") is None          # degrades, does NOT call the provider
    assert len(inits) == 1 and "base_url" in inits[0]               # only the proxy attempt, no direct bypass


# ── litellm seam (llm_router.complete) ─────────────────────────────────────

def _fake_litellm(monkeypatch):
    calls = []
    import litellm

    def _completion(**kw):
        calls.append(kw)
        return {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(litellm, "completion", _completion)
    return calls


def test_router_complete_via_proxy(monkeypatch):
    _proxy_on(monkeypatch)
    calls = _fake_litellm(monkeypatch)
    assert llm_router.complete("s", "u", model="gpt-4o-mini", stage="dedup", workspace_slug="acme") == "ok"
    assert calls[0]["model"] == "litellm_proxy/gpt-4o-mini"
    assert calls[0]["api_base"] == "http://proxy:4000"
    assert calls[0]["api_key"] == "sk-proxy"
    # tags ride the request body (extra_body.metadata) so the proxy records them as request_tags
    assert calls[0]["extra_body"] == {"metadata": {"tags": ["stage:dedup", "ws:acme"]}}


def test_router_complete_direct_when_flag_off(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROXY_ENABLED", False)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-openai")
    calls = _fake_litellm(monkeypatch)
    assert llm_router.complete("s", "u", model="gpt-4o-mini") == "ok"
    assert calls[0]["model"] == "gpt-4o-mini"
    assert calls[0]["api_key"] == "sk-openai" and "api_base" not in calls[0]
