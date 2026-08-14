"""P0.1 (atlas #590) — greenfield scaffold plumbing: the `starter` path through freestyle_client +
preview_provisioning. Unit-level (no live Freestyle VM): we monkeypatch the HTTP layer and assert the
request body + routing are correct."""
from app.core.config import settings
from app.services import freestyle_client, preview_provisioning


def test_create_preview_requires_repo_or_starter(monkeypatch):
    monkeypatch.setattr(freestyle_client.settings, "FREESTYLE_SERVICE_URL", "http://svc", raising=False)
    # Neither repo_url nor starter → refused (returns None), and no HTTP call is made.
    called = {"n": 0}
    monkeypatch.setattr(freestyle_client, "_api", lambda *a, **k: called.__setitem__("n", called["n"] + 1))
    assert freestyle_client.create_preview() is None
    assert called["n"] == 0


def test_create_preview_sends_starter_not_repo(monkeypatch):
    monkeypatch.setattr(freestyle_client.settings, "FREESTYLE_SERVICE_URL", "http://svc", raising=False)
    captured = {}

    def fake_api(method, path, body=None, timeout=60.0):
        captured["method"], captured["path"], captured["body"] = method, path, body
        return {"id": "vm-123", "previewUrl": "https://preview-vm-123.style.dev"}

    monkeypatch.setattr(freestyle_client, "_api", fake_api)
    out = freestyle_client.create_preview(starter="vite-react-supabase",
                                          env={"VITE_SUPABASE_URL": "https://x.supabase.co"})
    assert out == {"env_id": "vm-123", "preview_url": "https://preview-vm-123.style.dev"}
    assert captured["path"] == "/preview"
    body = captured["body"]
    assert body["starter"] == "vite-react-supabase"
    assert "repoUrl" not in body                       # greenfield → no clone URL
    assert body["env"]["VITE_SUPABASE_URL"] == "https://x.supabase.co"


def test_provision_generated_preview_disabled(monkeypatch):
    monkeypatch.setattr(preview_provisioning, "is_generate_enabled", lambda: False)
    out = preview_provisioning.provision_generated_preview(starter="vite-react-supabase", spec_name="demo")
    assert out["enabled"] is False and "reason" in out


def test_provision_generated_preview_passes_starter(monkeypatch):
    monkeypatch.setattr(preview_provisioning, "is_generate_enabled", lambda: True)
    seen = {}

    def fake_create(**kwargs):
        seen.update(kwargs)
        return {"env_id": "vm-9", "preview_url": "https://preview-vm-9.style.dev"}

    monkeypatch.setattr(freestyle_client, "create_preview", fake_create)
    out = preview_provisioning.provision_generated_preview(
        starter="vite-react-supabase", spec_name="demo", run_id="r1", brief="a todo app")
    assert out["preview_url"] == "https://preview-vm-9.style.dev"
    assert out["freestyle_env_id"] == "vm-9"
    assert seen["starter"] == "vite-react-supabase"
    assert seen["brief"] == "a todo app"
    assert "repo_url" not in seen or seen.get("repo_url") is None


def test_pooled_supabase_env_injected(monkeypatch):
    monkeypatch.setattr(preview_provisioning, "is_generate_enabled", lambda: True)
    monkeypatch.setattr(settings, "PREVIEW_SUPABASE_URL", "https://pool.supabase.co", raising=False)
    monkeypatch.setattr(settings, "PREVIEW_SUPABASE_ANON_KEY", "anon-123", raising=False)
    seen = {}
    monkeypatch.setattr(freestyle_client, "create_preview",
                        lambda **kw: (seen.update(kw), {"env_id": "v", "preview_url": "https://p"})[1])
    preview_provisioning.provision_generated_preview(starter="vite-react-supabase", spec_name="demo")
    assert seen["env"]["VITE_SUPABASE_URL"] == "https://pool.supabase.co"
    assert seen["env"]["VITE_SUPABASE_ANON_KEY"] == "anon-123"


def test_extra_env_overrides_pooled_supabase(monkeypatch):
    monkeypatch.setattr(preview_provisioning, "is_generate_enabled", lambda: True)
    monkeypatch.setattr(settings, "PREVIEW_SUPABASE_URL", "https://pool.supabase.co", raising=False)
    monkeypatch.setattr(settings, "PREVIEW_SUPABASE_ANON_KEY", "anon-123", raising=False)
    seen = {}
    monkeypatch.setattr(freestyle_client, "create_preview",
                        lambda **kw: (seen.update(kw), {"env_id": "v", "preview_url": "https://p"})[1])
    # A caller (e.g. Publish with the user's real project) overrides the pooled defaults.
    preview_provisioning.provision_generated_preview(
        starter="vite-react-supabase", spec_name="demo",
        extra_env={"VITE_SUPABASE_URL": "https://own.supabase.co"})
    assert seen["env"]["VITE_SUPABASE_URL"] == "https://own.supabase.co"   # override wins
    assert seen["env"]["VITE_SUPABASE_ANON_KEY"] == "anon-123"             # pooled fills the rest
