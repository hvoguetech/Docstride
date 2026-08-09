"""Form-based connector connections (CUSTOM_AUTH / BASIC_AUTH / SECRET_TEXT) — atlas #506 follow-up.

The connection machinery lives in Activepieces; our proxy just passes the right ``value`` shape
through and surfaces the connect-form schema. These cover the shaping helpers + the catalog
``connectable``/``auth_fields`` flags + the create-connection routing (engine mocked; no real AP)."""

from __future__ import annotations

import types

import pytest

from app.services import activepieces_client as ap
from app.services import connector_engine


# ── pure: auth_schema (AP auth block → connect-form fields) ────────────────────────

def test_auth_schema_secret_text():
    atype, fields = ap.auth_schema({"type": "SECRET_TEXT", "displayName": "API Key"})
    assert atype == "SECRET_TEXT"
    assert fields == [{"name": "secret_text", "label": "API Key",
                       "type": "SECRET_TEXT", "required": True, "secret": True}]


def test_auth_schema_custom_auth_jira():
    auth = {"type": "CUSTOM_AUTH", "props": {
        "instanceUrl": {"type": "SHORT_TEXT", "displayName": "Instance URL", "required": True},
        "email": {"type": "SHORT_TEXT", "displayName": "Email", "required": True},
        "apiToken": {"type": "SECRET_TEXT", "displayName": "API Token", "required": True},
    }}
    atype, fields = ap.auth_schema(auth)
    assert atype == "CUSTOM_AUTH"
    by = {f["name"]: f for f in fields}
    assert set(by) == {"instanceUrl", "email", "apiToken"}
    assert by["instanceUrl"]["label"] == "Instance URL" and by["instanceUrl"]["secret"] is False
    assert by["apiToken"]["secret"] is True          # SECRET_TEXT prop → masked field


def test_auth_schema_basic_auth():
    atype, fields = ap.auth_schema({"type": "BASIC_AUTH"})
    assert atype == "BASIC_AUTH"
    assert [f["name"] for f in fields] == ["username", "password"]
    assert fields[1]["secret"] is True


def test_auth_schema_oauth2_client_creds():
    atype, fields = ap.auth_schema({"type": "OAUTH2"})
    assert atype == "OAUTH2"
    assert [f["name"] for f in fields] == ["client_id", "client_secret"]


# ── pure: _build_connection_value (form fields → AP value payload) ─────────────────

def test_build_value_shapes():
    assert ap._build_connection_value("SECRET_TEXT", {"secret_text": "k"}) == \
        {"type": "SECRET_TEXT", "secret_text": "k"}
    assert ap._build_connection_value("BASIC_AUTH", {"username": "u", "password": "p"}) == \
        {"type": "BASIC_AUTH", "username": "u", "password": "p"}
    cv = ap._build_connection_value("CUSTOM_AUTH", {"instanceUrl": "x", "email": "e", "apiToken": "t"})
    assert cv == {"type": "CUSTOM_AUTH", "props": {"instanceUrl": "x", "email": "e", "apiToken": "t"}}


def test_build_value_rejects_unsupported():
    with pytest.raises(ap.ActivepiecesError):
        ap._build_connection_value("OAUTH2", {})


# ── catalog: enabled / connectable / auth_fields per auth kind ─────────────────────

_PIECES = [
    {"name": "@activepieces/piece-jira-cloud", "displayName": "Jira Cloud", "pieceType": "OFFICIAL",
     "auth": {"type": "CUSTOM_AUTH", "props": {
         "instanceUrl": {"type": "SHORT_TEXT", "displayName": "Instance URL", "required": True},
         "email": {"type": "SHORT_TEXT", "displayName": "Email", "required": True},
         "apiToken": {"type": "SECRET_TEXT", "displayName": "API Token", "required": True}}}},
    {"name": "@activepieces/piece-openai", "displayName": "OpenAI", "pieceType": "OFFICIAL",
     "auth": {"type": "SECRET_TEXT", "displayName": "API Key"}},
    {"name": "@activepieces/piece-slack", "displayName": "Slack", "pieceType": "OFFICIAL",
     "auth": {"type": "OAUTH2"}},
    {"name": "@activepieces/piece-notion", "displayName": "Notion", "pieceType": "OFFICIAL",
     "auth": {"type": "OAUTH2"}},
]


@pytest.fixture()
def catalog(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "ACTIVEPIECES_URL", "http://ap.test")
    # deterministic enabled-set: jira + openai + slack enabled; notion NOT enabled
    monkeypatch.setattr(settings, "CONNECTOR_ALLOWLIST", "jira-cloud,openai,slack")
    monkeypatch.setattr(ap, "list_pieces", lambda: list(_PIECES))


def test_catalog_flags(client, support_ws, catalog):
    r = client.get(f"/api/v1/workspaces/{support_ws.slug}/connectors")
    assert r.status_code == 200
    by = {c["key"]: c for c in r.json()["connectors"]}

    # CUSTOM_AUTH, enabled → connectable, with its 3 form fields
    jira = by["jira-cloud"]
    assert jira["enabled"] and jira["connectable"] and jira["auth_type"] == "CUSTOM_AUTH"
    assert {f["name"] for f in jira["auth_fields"]} == {"instanceUrl", "email", "apiToken"}

    # SECRET_TEXT, enabled → connectable
    assert by["openai"]["connectable"] and by["openai"]["auth_fields"][0]["name"] == "secret_text"

    # OAUTH2, enabled → connectable via the consent flow (client_id/secret fields), oauth=True
    assert by["slack"]["enabled"] and by["slack"]["connectable"] and by["slack"]["oauth"] is True
    assert [f["name"] for f in by["slack"]["auth_fields"]] == ["client_id", "client_secret"]

    # not in allow-list → not enabled (→ "not enabled")
    assert by["notion"]["enabled"] is False and by["notion"]["connectable"] is False


# ── catalog: de-dup packages that collapse to the same key (Cashfree) ──────────────

def test_piece_preference_prefers_canonical_then_version():
    from app.api import connectors as c
    stray = {"name": "@activepieces/cashfree-payments", "version": "0.0.1"}
    canon = {"name": "@activepieces/piece-cashfree-payments", "version": "0.1.7"}
    assert c._piece_preference(canon) > c._piece_preference(stray)         # canonical wins
    lo = {"name": "@activepieces/piece-x", "version": "1.2.0"}
    hi = {"name": "@activepieces/piece-x", "version": "1.10.0"}
    assert c._piece_preference(hi) > c._piece_preference(lo)               # 1.10 > 1.2 numerically


def test_catalog_collapses_duplicate_key(client, support_ws, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "ACTIVEPIECES_URL", "http://ap.test")
    monkeypatch.setattr(settings, "CONNECTOR_ALLOWLIST", "cashfree-payments")
    pieces = [
        {"name": "@activepieces/cashfree-payments", "displayName": "Cashfree Payments",
         "pieceType": "OFFICIAL", "version": "0.0.1", "auth": {"type": "SECRET_TEXT"}},
        {"name": "@activepieces/piece-cashfree-payments", "displayName": "Cashfree Payments",
         "pieceType": "OFFICIAL", "version": "0.1.7", "auth": {"type": "SECRET_TEXT"}},
    ]
    monkeypatch.setattr(ap, "list_pieces", lambda: list(pieces))
    r = client.get(f"/api/v1/workspaces/{support_ws.slug}/connectors")
    assert r.status_code == 200
    cf = [c for c in r.json()["connectors"] if c["key"] == "cashfree-payments"]
    assert len(cf) == 1                                              # rendered once, not twice
    assert cf[0]["piece_name"] == "@activepieces/piece-cashfree-payments"  # canonical/highest ver


# ── create: routes auth_type + fields to the engine; validates ─────────────────────

@pytest.fixture()
def mock_engine(monkeypatch):
    seen = {}

    class _FakeEngine:
        def create_connection(self, db, ws, *, connector_key, piece_name, display_name,
                              auth_type, fields, created_by_id):
            seen.update(connector_key=connector_key, piece_name=piece_name, display_name=display_name,
                        auth_type=auth_type, fields=fields)
            return types.SimpleNamespace(id="conn-1", connector_key=connector_key,
                                         piece_name=piece_name, display_name=display_name, created_at=None)

    monkeypatch.setattr(ap, "is_configured", lambda: True)
    monkeypatch.setattr(connector_engine, "resolve_connector_engine", lambda engine=None: _FakeEngine())
    from app.core.config import settings
    monkeypatch.setattr(settings, "CONNECTOR_ALLOWLIST", "jira-cloud,openai")
    return seen


def _post(client, slug, body):
    return client.post(f"/api/v1/workspaces/{slug}/connectors/connections", json=body)


def test_create_custom_auth_routes_fields(client, support_ws, mock_engine):
    r = _post(client, support_ws.slug, {
        "connector_key": "jira-cloud", "piece_name": "@activepieces/piece-jira-cloud",
        "display_name": "My Jira", "auth_type": "CUSTOM_AUTH",
        "fields": {"instanceUrl": "https://x.atlassian.net", "email": "a@b.com", "apiToken": "tok"},
    })
    assert r.status_code == 201, r.text
    assert mock_engine["auth_type"] == "CUSTOM_AUTH"
    assert mock_engine["fields"] == {"instanceUrl": "https://x.atlassian.net", "email": "a@b.com", "apiToken": "tok"}


def test_create_backcompat_secret(client, support_ws, mock_engine):
    r = _post(client, support_ws.slug, {
        "connector_key": "openai", "piece_name": "@activepieces/piece-openai",
        "display_name": "OpenAI", "secret": "sk-123",
    })
    assert r.status_code == 201, r.text
    assert mock_engine["auth_type"] == "SECRET_TEXT" and mock_engine["fields"] == {"secret_text": "sk-123"}


def test_create_missing_required_field_422(client, support_ws, mock_engine):
    r = _post(client, support_ws.slug, {
        "connector_key": "jira-cloud", "piece_name": "@activepieces/piece-jira-cloud",
        "display_name": "My Jira", "auth_type": "CUSTOM_AUTH",
        "fields": {"instanceUrl": "https://x.atlassian.net", "email": "  ", "apiToken": "tok"},
    })
    assert r.status_code == 422


def test_create_rejects_oauth2(client, support_ws, mock_engine):
    r = _post(client, support_ws.slug, {
        "connector_key": "jira-cloud", "piece_name": "@activepieces/piece-jira-cloud",
        "display_name": "x", "auth_type": "OAUTH2", "fields": {"a": "b"},
    })
    assert r.status_code == 422


# ── enablement posture: all-enabled by default, narrowable via env ─────────────────

def test_enablement_default_all(monkeypatch):
    from app.core.config import settings
    from app.api import connectors as c
    for raw in ("", "*"):
        monkeypatch.setattr(settings, "CONNECTOR_ALLOWLIST", raw)
        assert c._allowed_connector_keys() is None          # None → everything enabled
        assert c._connector_enabled("some-random-connector") is True


def test_enablement_vetted_sentinel(monkeypatch):
    from app.core.config import settings
    from app.api import connectors as c
    monkeypatch.setattr(settings, "CONNECTOR_ALLOWLIST", "vetted")
    assert c._connector_enabled("jira-cloud") is True        # in the curated set
    assert c._connector_enabled("cashfree-payments") is False  # not in the curated set


def test_enablement_explicit_list(monkeypatch):
    from app.core.config import settings
    from app.api import connectors as c
    monkeypatch.setattr(settings, "CONNECTOR_ALLOWLIST", "openai, slack")
    assert c._connector_enabled("openai") is True and c._connector_enabled("slack") is True
    assert c._connector_enabled("jira-cloud") is False


# ── OAuth2: schema, catalog flag, start/callback consent flow ──────────────────────

def test_auth_schema_oauth2_list_form():
    atype, fields = ap.auth_schema([{"type": "OAUTH2", "authUrl": "x", "scope": ["a"]}])
    assert atype == "OAUTH2"
    assert [f["name"] for f in fields] == ["client_id", "client_secret"]
    assert fields[1]["secret"] is True


def test_catalog_marks_oauth2(client, support_ws, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "ACTIVEPIECES_URL", "http://ap.test")
    monkeypatch.setattr(settings, "CONNECTOR_ALLOWLIST", "*")
    pieces = [{"name": "@activepieces/piece-google-sheets", "displayName": "Google Sheets",
               "pieceType": "OFFICIAL",
               "auth": [{"type": "OAUTH2", "authUrl": "https://g/auth", "scope": ["s1", "s2"]}]}]
    monkeypatch.setattr(ap, "list_pieces", lambda: list(pieces))
    r = client.get(f"/api/v1/workspaces/{support_ws.slug}/connectors")
    g = next(c for c in r.json()["connectors"] if c["key"] == "google-sheets")
    assert g["auth_type"] == "OAUTH2" and g["oauth"] is True and g["connectable"] is True
    assert [f["name"] for f in g["auth_fields"]] == ["client_id", "client_secret"]


@pytest.fixture()
def oauth_env(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "CONNECTOR_ALLOWLIST", "*")
    monkeypatch.setattr(settings, "CONNECTOR_OAUTH_REDIRECT_BASE", "https://api.test")
    monkeypatch.setattr(ap, "is_configured", lambda: True)
    monkeypatch.setattr(ap, "piece_oauth2_meta", lambda pn: {
        "auth_url": "https://accounts.google.com/o/oauth2/auth", "scope": "s1 s2",
        "pkce": False, "authorization_method": None})


def _start(client, slug, **over):
    body = {"slug": slug, "connector_key": "google-sheets",
            "piece_name": "@activepieces/piece-google-sheets", "display_name": "Sheets",
            "client_id": "cid", "client_secret": "csecret"}
    body.update(over)
    return client.post("/api/v1/connector-oauth/start", json=body)


def test_oauth_start_returns_authorize_url(client, support_ws, oauth_env):
    r = _start(client, support_ws.slug)
    assert r.status_code == 200, r.text
    url = r.json()["authorize_url"]
    assert url.startswith("https://accounts.google.com/o/oauth2/auth?")
    assert "client_id=cid" in url and "state=" in url
    assert "redirect_uri=https%3A%2F%2Fapi.test%2Fapi%2Fv1%2Fconnector-oauth%2Fcallback" in url


def test_oauth_start_requires_creds(client, support_ws, oauth_env):
    r = _start(client, support_ws.slug, client_id="  ", client_secret="")
    assert r.status_code == 422


def test_oauth_callback_completes(client, support_ws, oauth_env, monkeypatch):
    import types
    from urllib.parse import parse_qs, urlsplit
    seen = {}

    class _Eng:
        def create_oauth2_connection(self, db, ws, **kw):
            seen.update(kw); return types.SimpleNamespace(id="c1")

    monkeypatch.setattr(connector_engine, "resolve_connector_engine", lambda engine=None: _Eng())
    state = parse_qs(urlsplit(_start(client, support_ws.slug).json()["authorize_url"]).query)["state"][0]
    cb = client.get(f"/api/v1/connector-oauth/callback?code=AUTHCODE&state={state}")
    assert cb.status_code == 200 and "connected" in cb.text.lower()
    assert seen["code"] == "AUTHCODE" and seen["client_id"] == "cid" and seen["client_secret"] == "csecret"
    assert seen["redirect_url"].endswith("/api/v1/connector-oauth/callback")


def test_oauth_callback_rejects_bad_state(client, oauth_env):
    cb = client.get("/api/v1/connector-oauth/callback?code=x&state=not-a-valid-token")
    assert cb.status_code == 200 and "fail" in cb.text.lower()
