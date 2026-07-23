"""Contract tests for freestyle_client.create_preview (atlas #305).

Pins the backward-compatible contract: with no `run_recipe`, the request body carries no `runRecipe`
key (today's path); with a recipe, it's sent through. Guards the isolation promise for the preview
path as the attach-existing-repo work lands.
"""


def test_create_preview_omits_runrecipe_when_absent(monkeypatch):
    from app.core.config import settings
    from app.services import freestyle_client

    monkeypatch.setattr(settings, "FREESTYLE_SERVICE_URL", "http://freestyle-svc")
    captured: dict = {}

    def fake_api(method, path, body=None, timeout=60.0):
        captured["path"] = path
        captured["body"] = body
        return {"id": "vm1", "previewUrl": "https://preview-vm1.style.dev"}

    monkeypatch.setattr(freestyle_client, "_api", fake_api)
    out = freestyle_client.create_preview(repo_url="https://github.com/x/y", project_type="nextjs")

    assert out == {"env_id": "vm1", "preview_url": "https://preview-vm1.style.dev"}
    assert captured["path"] == "/preview"
    assert "runRecipe" not in captured["body"]          # backward-compat: no recipe → no key
    assert captured["body"]["projectType"] == "nextjs"


def test_create_preview_sends_runrecipe_when_present(monkeypatch):
    from app.core.config import settings
    from app.services import freestyle_client

    monkeypatch.setattr(settings, "FREESTYLE_SERVICE_URL", "http://freestyle-svc")
    captured: dict = {}

    def fake_api(method, path, body=None, timeout=60.0):
        captured["body"] = body
        return {"id": "vm2", "previewUrl": "https://preview-vm2.style.dev"}

    monkeypatch.setattr(freestyle_client, "_api", fake_api)
    recipe = {"project_type": "nextjs", "install": "pnpm install", "dev": "pnpm run dev",
              "port": 3000, "subdir": "apps/web"}
    out = freestyle_client.create_preview(repo_url="https://github.com/x/y", run_recipe=recipe)

    assert out["env_id"] == "vm2"
    assert captured["body"]["runRecipe"] == recipe


def test_create_preview_disabled_returns_none(monkeypatch):
    from app.core.config import settings
    from app.services import freestyle_client

    monkeypatch.setattr(settings, "FREESTYLE_SERVICE_URL", None)
    assert freestyle_client.create_preview(repo_url="https://github.com/x/y") is None
