"""Per-workspace LiteLLM virtual-key provisioning + budget (atlas #490 P3 / #493).

DB-free: uses a fake workspace object + fake session so it doesn't depend on the schema; the proxy
admin HTTP is mocked. Covers mint+store, idempotency, no-op-without-proxy, and budget push.
"""

import types
from decimal import Decimal

from app.core.config import settings
from app.core.crypto import encrypt_secret, decrypt_secret
from app.services import llm_budget


class _FakeDB:
    def add(self, *a): pass
    def commit(self): pass
    def refresh(self, *a): pass


def _ws(**kw):
    d = dict(slug="acme", llm_virtual_key_enc=None, llm_monthly_budget_usd=None)
    d.update(kw)
    return types.SimpleNamespace(**d)


def _proxy(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROXY_URL", "http://proxy:4000")
    monkeypatch.setattr(settings, "LLM_PROXY_MASTER_KEY", "sk-master")


def _mock_httpx(monkeypatch, responses):
    import httpx
    calls = []

    class _R:
        def __init__(self, j): self._j = j; self.content = b"{}"
        def raise_for_status(self): pass
        def json(self): return self._j

    def _request(method, url, **kw):
        calls.append((method, url, kw.get("json")))
        return _R(responses.pop(0))

    monkeypatch.setattr(httpx, "request", _request)
    return calls


def test_ensure_key_mints_and_stores(monkeypatch):
    _proxy(monkeypatch)
    calls = _mock_httpx(monkeypatch, [{"key": "sk-vk-123"}])
    ws = _ws()
    assert llm_budget.ensure_workspace_key(_FakeDB(), ws) == "sk-vk-123"
    assert calls[0][0] == "POST" and calls[0][1].endswith("/key/generate")
    assert calls[0][2]["key_alias"] == "ws-acme"
    assert decrypt_secret(ws.llm_virtual_key_enc) == "sk-vk-123"  # stored, encrypted


def test_ensure_key_idempotent(monkeypatch):
    _proxy(monkeypatch)
    ws = _ws(llm_virtual_key_enc=encrypt_secret("sk-existing"))
    calls = _mock_httpx(monkeypatch, [])  # no HTTP call expected
    assert llm_budget.ensure_workspace_key(_FakeDB(), ws) == "sk-existing"
    assert calls == []


def test_ensure_key_noop_without_proxy(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROXY_URL", None)
    monkeypatch.setattr(settings, "LLM_PROXY_MASTER_KEY", None)
    monkeypatch.setattr(settings, "LLM_PROXY_API_KEY", None)
    assert llm_budget.ensure_workspace_key(_FakeDB(), _ws()) is None


def test_set_budget_pushes_cap_to_key(monkeypatch):
    _proxy(monkeypatch)
    ws = _ws(llm_virtual_key_enc=encrypt_secret("sk-vk"))
    calls = _mock_httpx(monkeypatch, [{}])  # /key/update
    llm_budget.set_workspace_budget(_FakeDB(), ws, Decimal("200"))
    assert ws.llm_monthly_budget_usd == Decimal("200")
    assert calls[0][1].endswith("/key/update")
    assert calls[0][2]["key"] == "sk-vk" and calls[0][2]["max_budget"] == 200.0


def test_mint_includes_budget_when_set(monkeypatch):
    _proxy(monkeypatch)
    calls = _mock_httpx(monkeypatch, [{"key": "sk-vk-b"}])
    ws = _ws(llm_monthly_budget_usd=Decimal("50"))
    llm_budget.ensure_workspace_key(_FakeDB(), ws)
    assert calls[0][2]["max_budget"] == 50.0 and calls[0][2]["budget_duration"] == "30d"
