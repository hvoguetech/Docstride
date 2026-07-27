"""Linear OAuth connect — P1 (#414).

Covers OUR routing/auth/state/token-storage/signature logic; the Linear network surface
(OAuth exchange, GraphQL, webhook) is monkeypatched. Mirrors test_github.py conventions.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid

import pytest

from app.core.config import settings
from app.core.crypto import decrypt_secret
from app.models.sync_integration import WorkspaceLinearConnection
from app.services import linear_install
from app.services.connectors import linear_api


class _FakeResp:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text or str(self._payload)

    def json(self):
        return self._payload


@pytest.fixture()
def platform_linear(monkeypatch):
    """Resolve platform-env Linear OAuth creds so `configured` is True."""
    monkeypatch.setattr(settings, "LINEAR_CLIENT_ID", "lin_client", raising=False)
    monkeypatch.setattr(settings, "LINEAR_CLIENT_SECRET", "lin_secret", raising=False)
    monkeypatch.setattr(settings, "LINEAR_WEBHOOK_SECRET", "lin_wh", raising=False)


# ── signed OAuth state (CSRF + workspace binding) ─────────────────────────────────────
def test_state_round_trip():
    tok = linear_install.sign_state("ws-abc")
    assert linear_install.verify_state(tok) == "ws-abc"


def test_state_tamper_rejected():
    import base64
    # a forged token: valid shape, correct workspace, but a signature not made with SECRET_KEY
    forged = base64.urlsafe_b64encode(b"ws-evil:9999999999:deadbeefsig").decode()
    assert linear_install.verify_state(forged) is None
    assert linear_install.verify_state("not-a-state") is None


def test_state_expired(monkeypatch):
    monkeypatch.setattr(linear_install.time, "time", lambda: 1000.0)
    tok = linear_install.sign_state("ws-abc")
    monkeypatch.setattr(linear_install.time, "time",
                        lambda: 1000.0 + linear_install._STATE_MAX_AGE + 5)
    assert linear_install.verify_state(tok) is None


# ── OAuth client helpers ──────────────────────────────────────────────────────────────
def test_authorize_url_carries_params():
    url = linear_api.oauth_authorize_url(client_id="cid", redirect_uri="https://api/cb",
                                         state="st8", scopes="read,write")
    assert url.startswith(linear_api.LINEAR_OAUTH_AUTHORIZE_URL)
    assert "client_id=cid" in url and "state=st8" in url
    assert "response_type=code" in url and "scope=read%2Cwrite" in url


def test_exchange_oauth_code_parses_token(monkeypatch):
    captured = {}

    def fake_post(url, data=None, headers=None, timeout=None):
        captured["url"] = url
        captured["data"] = data
        return _FakeResp(200, {"access_token": "tok_123", "token_type": "Bearer",
                               "expires_in": 315360000, "scope": "read,write"})

    monkeypatch.setattr(linear_api.httpx, "post", fake_post)
    data = linear_api.exchange_oauth_code("code_x", client_id="cid", client_secret="sec",
                                          redirect_uri="https://api/cb")
    assert data and data["access_token"] == "tok_123"
    assert captured["data"]["grant_type"] == "authorization_code"
    assert captured["data"]["code"] == "code_x"


def test_exchange_oauth_code_no_token_is_none(monkeypatch):
    monkeypatch.setattr(linear_api.httpx, "post",
                        lambda *a, **k: _FakeResp(200, {"error": "invalid_grant"}))
    assert linear_api.exchange_oauth_code("bad", client_id="c", client_secret="s",
                                          redirect_uri="u") is None


# ── GraphQL reads ─────────────────────────────────────────────────────────────────────
def test_list_teams_parses_nodes(monkeypatch):
    monkeypatch.setattr(linear_api.httpx, "post", lambda *a, **k: _FakeResp(
        200, {"data": {"teams": {"nodes": [{"id": "t1", "name": "Eng", "key": "ENG"}]}}}))
    teams = linear_api.list_teams("tok")
    assert teams == [{"id": "t1", "name": "Eng", "key": "ENG"}]


def test_get_viewer_returns_org(monkeypatch):
    monkeypatch.setattr(linear_api.httpx, "post", lambda *a, **k: _FakeResp(
        200, {"data": {"viewer": {"id": "u1", "name": "A", "email": "a@x.io"},
                       "organization": {"id": "org1", "name": "Acme", "urlKey": "acme"}}}))
    data = linear_api.get_viewer("tok")
    assert data["organization"]["id"] == "org1"


def test_gql_returns_none_on_graphql_errors(monkeypatch):
    monkeypatch.setattr(linear_api.httpx, "post", lambda *a, **k: _FakeResp(
        200, {"errors": [{"message": "nope"}]}))
    assert linear_api.list_teams("tok") == []       # helper swallows None → []


# ── webhook signature ────────────────────────────────────────────────────────────────
def test_verify_webhook_signature():
    secret, body = "whsec", b'{"action":"update"}'
    good = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert linear_api.verify_webhook_signature(secret, body, good) is True
    assert linear_api.verify_webhook_signature(secret, body, "deadbeef") is False
    assert linear_api.verify_webhook_signature(secret, body, None) is False
    assert linear_api.verify_webhook_signature("", body, good) is False


# ── connection storage (DB) ───────────────────────────────────────────────────────────
def test_store_and_read_connection_encrypts_token(db, support_ws):
    row = linear_install.store_connection(
        db, support_ws.id, access_token="secret-tok", scope="read,write",
        expires_in=3600, org={"id": "org1", "name": "Acme"})
    assert isinstance(row, WorkspaceLinearConnection)
    # token is stored encrypted, not plaintext
    assert row.access_token_enc != "secret-tok"
    assert decrypt_secret(row.access_token_enc) == "secret-tok"
    assert linear_install.access_token(db, support_ws.id) == "secret-tok"
    assert row.linear_org_id == "org1" and row.expires_at is not None
    assert linear_install.workspace_connected(db, support_ws.id) is True


def test_store_connection_upserts(db, support_ws):
    linear_install.store_connection(db, support_ws.id, access_token="tok1", org={"id": "o1"})
    linear_install.store_connection(db, support_ws.id, access_token="tok2", org={"id": "o1"})
    rows = (db.query(WorkspaceLinearConnection)
            .filter(WorkspaceLinearConnection.workspace_id == support_ws.id).all())
    assert len(rows) == 1 and linear_install.access_token(db, support_ws.id) == "tok2"


def test_resolve_workspace_by_org(db, support_ws):
    linear_install.store_connection(db, support_ws.id, access_token="tok", org={"id": "org-xyz"})
    assert linear_install.resolve_workspace_by_org(db, "org-xyz") == support_ws.id
    assert linear_install.resolve_workspace_by_org(db, "nope") is None


def test_disconnect_removes_connection(db, support_ws):
    linear_install.store_connection(db, support_ws.id, access_token="tok", org={"id": "o1"})
    assert linear_install.disconnect(db, support_ws.id) is True
    assert linear_install.workspace_connected(db, support_ws.id) is False
    assert linear_install.disconnect(db, support_ws.id) is False   # idempotent


# ── endpoints ─────────────────────────────────────────────────────────────────────────
def test_status_unconfigured(client, support_ws):
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/linear")
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is False and body["connected"] is False
    assert body["authorize_url"] is None


def test_status_configured_has_authorize_url(client, support_ws, platform_linear):
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/linear")
    body = resp.json()
    assert body["configured"] is True and body["connected"] is False
    assert body["authorize_url"] and "client_id=lin_client" in body["authorize_url"]


def test_status_connected_reports_org(client, db, support_ws, platform_linear):
    linear_install.store_connection(db, support_ws.id, access_token="tok",
                                    scope="read,write", org={"id": "o1", "name": "Acme"})
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/linear")
    body = resp.json()
    assert body["connected"] is True and body["org_name"] == "Acme"


def test_teams_endpoint(client, db, support_ws, monkeypatch):
    linear_install.store_connection(db, support_ws.id, access_token="tok", org={"id": "o1"})
    monkeypatch.setattr(linear_api, "list_teams",
                        lambda token: [{"id": "t1", "name": "Eng", "key": "ENG"}])
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/linear/teams")
    assert resp.status_code == 200
    assert resp.json() == [{"id": "t1", "name": "Eng", "key": "ENG"}]


def test_teams_requires_connection(client, support_ws):
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/linear/teams")
    assert resp.status_code == 400


def test_disconnect_endpoint(client, db, support_ws):
    linear_install.store_connection(db, support_ws.id, access_token="tok", org={"id": "o1"})
    resp = client.delete(f"/api/v1/workspaces/{support_ws.slug}/linear")
    assert resp.status_code == 204
    assert linear_install.workspace_connected(db, support_ws.id) is False


def test_non_owner_forbidden(client, db, support_ws, make_user):
    other = make_user(user_type="human")
    client.set_user(other)
    resp = client.get(f"/api/v1/workspaces/{support_ws.slug}/linear")
    assert resp.status_code == 403
