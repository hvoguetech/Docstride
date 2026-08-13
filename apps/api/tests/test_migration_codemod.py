"""Codemod planner + client.ts rewrite, and the Detect helpers Codemod depends on (atlas #333, #327).

Pure/deterministic — no VM, no network. Guards the repoint decision per detected cell and the
literal-only client.ts rewrite (never touches unrelated code; never leaks the service key).
"""

from app.services.migration_codemod import plan_codemod, rewrite_client_ts, oauth_checklist
from app.services.migration_engine import classify, _edge_secrets
from app.services.supabase_mgmt import anon_key


# ── plan_codemod: one assertion per matrix cell ─────────────────────────────
def test_situation_a_own_supabase_is_noop():
    plan = plan_codemod({"backend": "supabase", "situation": "own", "archetype": "classic_spa"}, {})
    assert plan["mode"] == "noop"
    assert plan["needs_anon_key"] is False


def test_tanstack_lovable_cloud_is_env_only():
    plan = plan_codemod(
        {"backend": "supabase", "situation": "lovable_cloud", "archetype": "tanstack_ssr"},
        {"supabase_url": "https://newref.supabase.co"})
    assert plan["mode"] == "env_only"
    assert plan["needs_anon_key"] is True
    assert "VITE_SUPABASE_URL" in plan["env_names"]


def test_classic_hardcoded_lovable_cloud_is_source_edit():
    plan = plan_codemod(
        {"backend": "supabase", "situation": "lovable_cloud", "archetype": "classic_spa",
         "client_hardcoded": True}, {})
    assert plan["mode"] == "source_edit"
    assert plan["source_edits"] == ["src/integrations/supabase/client.ts"]
    assert plan["needs_anon_key"] is True


def test_classic_env_reading_lovable_cloud_is_env_only():
    plan = plan_codemod(
        {"backend": "supabase", "situation": "lovable_cloud", "archetype": "classic_spa",
         "client_hardcoded": False}, {})
    assert plan["mode"] == "env_only"


def test_custom_api_manual_emits_vercel_rewrite():
    plan = plan_codemod({"backend": "custom_api", "api_base_urls": ["https://api.example.com"]}, {})
    assert plan["mode"] == "manual"                                    # no env override to use
    # even without env vars, it routes via the user's Vercel: base = /api + a rewrite to the backend
    assert plan["vercel_rewrites"] == [
        {"source": "/api/:path*", "destination": "https://api.example.com/:path*"}]


def test_custom_api_env_only_routes_through_vercel():
    # studytide-shaped: prod backend + dev + CORS proxy + analytics, with env-var overrides
    det = {
        "backend": "custom_api",
        "api_base_urls": ["http://localhost:5001", "https://api.allorigins.win/raw?url=",
                          "https://api.mixpanel.com", "https://py-be.edukator.ai"],
        "api_env_vars": ["VITE_APP_ENV", "VITE_API_BASE_URL"],
    }
    plan = plan_codemod(det, {})
    assert plan["mode"] == "env_only"
    # the frontend points at its OWN Vercel origin, NOT the raw backend
    assert plan["env_values"] == {"VITE_APP_ENV": "production", "VITE_API_BASE_URL": "/api"}
    # Vercel proxies /api → the external backend (no CORS)
    assert plan["vercel_rewrites"] == [
        {"source": "/api/:path*", "destination": "https://py-be.edukator.ai/:path*"}]
    # the CORS proxy is dropped (the rewrite replaces it)
    assert plan["drop_cors_proxy"] == ["https://api.allorigins.win/raw?url="]
    joined = " ".join(plan["notes"])
    assert "https://py-be.edukator.ai" not in plan["env_values"]["VITE_API_BASE_URL"]  # not the raw host
    assert "mixpanel" in joined and "leave as-is" in joined            # analytics untouched


def test_custom_api_url_classification():
    from app.services.migration_codemod import _classify_api_url
    assert _classify_api_url("http://localhost:5001") == "dev"
    assert _classify_api_url("https://api.allorigins.win/raw?url=") == "proxy"
    assert _classify_api_url("https://api.mixpanel.com") == "analytics"
    assert _classify_api_url("https://py-be.edukator.ai") == "backend"


def test_no_backend_is_noop():
    assert plan_codemod({"backend": "none"}, {})["mode"] == "noop"


# ── rewrite_client_ts: literal-only, surgical ───────────────────────────────
CLIENT_TS = '''import { createClient } from "@supabase/supabase-js";
const SUPABASE_URL = "https://oldref.supabase.co";
const SUPABASE_PUBLISHABLE_KEY = "eyJ_old_key";
export const supabase = createClient(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY);
'''


def test_rewrite_repoints_url_and_key():
    out = rewrite_client_ts(CLIENT_TS, "https://newref.supabase.co", "sb_publishable_new")
    assert 'SUPABASE_URL = "https://newref.supabase.co"' in out
    assert 'SUPABASE_PUBLISHABLE_KEY = "sb_publishable_new"' in out
    assert "oldref" not in out and "eyJ_old_key" not in out
    # unrelated code (the import + createClient call) is untouched
    assert 'from "@supabase/supabase-js"' in out
    assert "createClient(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY)" in out


def test_rewrite_noop_when_no_literals():
    src = "export const supabase = createClient(import.meta.env.VITE_SUPABASE_URL, x);"
    assert rewrite_client_ts(src, "https://new.supabase.co", "k") == src


# ── anon_key: both key schemes, never the secret key ────────────────────────
def test_anon_key_prefers_legacy_anon():
    keys = [{"name": "service_role", "api_key": "eyJ_service"},
            {"name": "anon", "api_key": "eyJ_anon"}]
    assert anon_key(keys) == "eyJ_anon"


def test_anon_key_new_scheme_publishable():
    keys = [{"name": "sb_secret_x", "api_key": "sb_secret_val"},
            {"name": "sb_publishable_x", "api_key": "sb_publishable_val"}]
    assert anon_key(keys) == "sb_publishable_val"


# ── oauth_checklist references the concrete target ref ──────────────────────
def test_oauth_checklist_has_target_callback():
    items = oauth_checklist({"backend": "supabase"}, {"supabase_ref": "newref"})
    assert any("newref.supabase.co/auth/v1/callback" in it for it in items)


# ── Detect helpers Codemod consumes ─────────────────────────────────────────
def test_edge_secrets_excludes_supabase_auto_env():
    files = {"supabase/functions/create-user/index.ts":
             "Deno.env.get('SUPABASE_SERVICE_ROLE_KEY'); Deno.env.get('STRIPE_SECRET_KEY')"}
    assert _edge_secrets(files) == ["STRIPE_SECRET_KEY"]


def test_classify_custom_api_captures_base_url():
    paths = {"src/config/environments.ts"}
    files = {"src/config/environments.ts": 'export const API_BASE = "https://api.acme.io/v1";'}
    det = classify(paths, files)
    assert det["backend"] == "custom_api"
    assert "https://api.acme.io/v1" in det["api_base_urls"]


# ── apply_mode: guided (default) must not touch the repo / Vercel ───────────────────

def test_codemod_branch_is_ros_migrate():
    from app.services.migration_codemod import CODEMOD_BRANCH
    assert CODEMOD_BRANCH == "ros/migrate"


def test_codemod_guided_default_mutates_nothing(db, repo, monkeypatch):
    from app.services import migration_codemod as mc, run_stream, freestyle_client, vercel_client
    from app.models.migration import Migration
    from app.models.agent_trace import AgentRun
    monkeypatch.setattr(run_stream, "publish", lambda *a, **k: None)

    calls = {"vm": 0, "vercel": 0}
    monkeypatch.setattr(freestyle_client, "run_commands",
                        lambda **k: calls.__setitem__("vm", calls["vm"] + 1) or {"results": []})
    monkeypatch.setattr(vercel_client, "set_env",
                        lambda *a, **k: calls.__setitem__("vercel", calls["vercel"] + 1))

    mig = Migration(
        repository_id=repo.id, source_repo="https://github.com/o/app.git",
        detected={"backend": "custom_api", "archetype": "classic_spa",
                  "api_base_urls": ["http://localhost:5001", "https://py-be.edukator.ai"],
                  "api_env_vars": ["VITE_APP_ENV", "VITE_API_BASE_URL"]},
        target={"vercel_project_id": "prj_1"}, status="running")
    db.add(mig); db.commit(); db.refresh(mig)
    run = AgentRun(repository_id=repo.id, runtime="migration_codemod", agent_name="migration-codemod",
                   engine_input={"migration_id": str(mig.id)},  # no apply_mode → defaults to guided
                   status="running")
    db.add(run); db.commit(); db.refresh(run)

    outcome = mc.MigrationCodemodEngine().execute(db, run)
    assert outcome.status == "completed"
    assert calls["vm"] == 0 and calls["vercel"] == 0            # touched NOTHING
    db.refresh(mig)
    art = mig.stages["codemod"]["artifacts"]
    assert art["apply_mode"] == "guided"
    # the change-set the user applies themselves is present
    assert art["plan"]["vercel_rewrites"] == [
        {"source": "/api/:path*", "destination": "https://py-be.edukator.ai/:path*"}]
