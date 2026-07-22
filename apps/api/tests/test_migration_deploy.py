"""Deploy stage pure helpers — ref selection, VM command build, URL parse, smoke logic (atlas #334).

No VM, no network. Guards the deterministic parts of `vercel deploy` orchestration.
"""

from types import SimpleNamespace

from app.services.migration_deploy import (
    deploy_ref, build_deploy_commands, parse_deploy_url, smoke_ok, smoke_checklist,
)


def _mig(stages=None, detected=None):
    return SimpleNamespace(stages=stages or {}, detected=detected or {})


# ── deploy_ref ──────────────────────────────────────────────────────────────
def test_deploy_ref_uses_codemod_branch_when_pushed():
    mig = _mig(stages={"codemod": {"artifacts": {"branch": "atlas/migrate"}}},
               detected={"source_ref": "main"})
    assert deploy_ref(mig) == "atlas/migrate"


def test_deploy_ref_falls_back_to_source_ref():
    mig = _mig(stages={"codemod": {"artifacts": {}}}, detected={"source_ref": "develop"})
    assert deploy_ref(mig) == "develop"


def test_deploy_ref_defaults_to_main():
    assert deploy_ref(_mig()) == "main"


# ── build_deploy_commands ────────────────────────────────────────────────────
def test_build_commands_preview_with_branch_checkout():
    cmds = build_deploy_commands("atlas/migrate", "main", production=False)
    assert any("git checkout atlas/migrate" in c for c in cmds)
    assert cmds[-1] == 'vercel deploy --yes --token "$VERCEL_TOKEN"'


def test_build_commands_production_flag():
    cmds = build_deploy_commands("main", "main", production=True)
    assert cmds[-1] == 'vercel deploy --prod --yes --token "$VERCEL_TOKEN"'
    # ref == default → no checkout step
    assert not any("git checkout" in c for c in cmds)


def test_build_commands_never_inlines_token():
    cmds = build_deploy_commands("main", "main", production=False)
    assert all("$VERCEL_TOKEN" in c or "vercel deploy" not in c for c in cmds)


# ── parse_deploy_url ─────────────────────────────────────────────────────────
def test_parse_deploy_url_takes_last_vercel_url():
    out = "Inspect: https://vercel.com/x\nPreview: https://my-app-abc123.vercel.app\n"
    assert parse_deploy_url(out) == "https://my-app-abc123.vercel.app"


def test_parse_deploy_url_none_when_absent():
    assert parse_deploy_url("no url here") is None
    assert parse_deploy_url("") is None


# ── smoke_ok ─────────────────────────────────────────────────────────────────
def test_smoke_ok_boots_on_non_server_error():
    assert smoke_ok(200) and smoke_ok(302) and smoke_ok(401)
    assert not smoke_ok(500) and not smoke_ok(502) and not smoke_ok(0)


# ── smoke_checklist ──────────────────────────────────────────────────────────
def test_smoke_checklist_covers_used_services():
    det = {"backend": "supabase", "services": {"storage": True, "edge_functions": True}}
    items = " ".join(smoke_checklist(det))
    assert "RLS" in items and "storage" in items and "edge function" in items


def test_smoke_checklist_minimal_for_no_backend():
    items = smoke_checklist({"backend": "none"})
    assert any("Sign in" in it for it in items)
    assert not any("RLS" in it for it in items)
