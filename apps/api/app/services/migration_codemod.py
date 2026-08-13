"""migration_codemod — repoint the app off Lovable onto the provisioned target (spec v3 Codemod).

The stage after Transfer. It rewires the app's backend wiring per the detected cell, so the
Vercel build talks to the migration TARGET instead of Lovable:

- Situation B (Lovable Cloud → the new project from Provision) needs a real key repoint:
    · TanStack SSR  → ENV-ONLY: set VITE_SUPABASE_* / SUPABASE_* on the Vercel project via the
      Vercel API. The generated ``src/integrations/supabase/*`` is NEVER edited.
    · Classic SPA (hardcoded client) → SOURCE EDIT: rewrite the URL + publishable-key string
      literals in ``src/integrations/supabase/client.ts`` in a VM and push branch ``atlas/migrate``.
    · Classic SPA (reads import.meta.env) → ENV-ONLY like TanStack.
- Situation A (own Supabase): keys are unchanged (same project) → no repoint; only the Lovable
  auth-lib swap + OAuth reconfig remain (surfaced as a human checklist).
- Custom external API: the backend is out of scope; we surface the detected base URL(s) to repoint
  manually.

The planner (:func:`plan_codemod`) and the client.ts rewrite (:func:`rewrite_client_ts`) are pure
and unit-tested; the VM execution mirrors Transfer (freestyle_client.run_commands). The
service-role/secret key is never fetched or written into a frontend artifact (NFR-4): only the
publishable/anon key is used client-side. OAuth reconfig (Google origins + Supabase provider) is a
human step — we emit a precise checklist rather than touching third-party consoles.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from typing import Optional

from sqlalchemy.orm import Session

from ..core.crypto import decrypt_secret
from ..models.agent_trace import AgentRun
from ..models.migration import Migration
from . import freestyle_client, github_install, github_scan, run_engine, supabase_mgmt, vercel_client
from .migration_engine import SourceParseError, parse_source_repo

logger = logging.getLogger(__name__)

_PREVIEW_MAX = 2000
CODEMOD_BRANCH = "ros/migrate"

# String-literal assignments in a Lovable-generated client.ts we repoint (name[:=]"...").
_URL_ASSIGN = re.compile(r'((?:SUPABASE_URL|VITE_SUPABASE_URL)\s*[:=]\s*)"[^"]*"')
_KEY_ASSIGN = re.compile(
    r'((?:SUPABASE_PUBLISHABLE_KEY|VITE_SUPABASE_PUBLISHABLE_KEY|SUPABASE_ANON_KEY'
    r'|VITE_SUPABASE_ANON_KEY|SUPABASE_KEY)\s*[:=]\s*)"[^"]*"'
)


# Buckets for detected external URLs so Codemod guides precisely, instead of "repoint everything".
_ANALYTICS_HOSTS = ("mixpanel", "google-analytics", "googletagmanager", "segment.io", "segment.com",
                    "posthog", "sentry.io", "amplitude", "hotjar", "fullstory", "datadoghq")
_PROXY_HOSTS = ("allorigins", "cors-anywhere", "corsproxy", "thingproxy")


def _classify_api_url(u: str) -> str:
    """Bucket a detected URL: dev (localhost) | proxy (CORS) | analytics (telemetry) | backend."""
    low = u.lower()
    if "localhost" in low or "127.0.0.1" in low or "0.0.0.0" in low:
        return "dev"
    if any(h in low for h in _PROXY_HOSTS):
        return "proxy"
    if any(h in low for h in _ANALYTICS_HOSTS):
        return "analytics"
    return "backend"


def rewrite_client_ts(content: str, url: str, key: str) -> str:
    """Repoint the hardcoded Supabase URL + publishable-key literals in a client.ts to the target.
    Pure/testable — only the RHS string of the known constant assignments is replaced, so unrelated
    code is untouched. Leaves content unchanged if the constants aren't present."""
    content = _URL_ASSIGN.sub(lambda m: f'{m.group(1)}"{url}"', content)
    content = _KEY_ASSIGN.sub(lambda m: f'{m.group(1)}"{key}"', content)
    return content


def plan_codemod(det: dict, target: dict) -> dict:
    """Deterministic repoint plan from the detected cell + provisioned target. Pure/testable.

    Returns ``{mode, env_names, source_edits, needs_anon_key, notes}`` where ``mode`` ∈
    ``env_only`` | ``source_edit`` | ``manual`` | ``noop``."""
    archetype = det.get("archetype")
    backend = det.get("backend")
    situation = det.get("situation")
    notes: list[str] = []
    env_names: list[str] = []
    source_edits: list[str] = []

    if backend == "supabase":
        if situation == "own":
            notes.append("Situation A — the app already points at your Supabase; no key repoint "
                         "needed (only the Lovable auth-lib swap + Vercel build).")
            return {"mode": "noop", "env_names": [], "source_edits": [],
                    "needs_anon_key": False, "notes": notes}
        # Situation B (Lovable Cloud) — repoint to the freshly provisioned project.
        if archetype == "tanstack_ssr":
            notes.append("TanStack SSR — repoint is ENV-ONLY (Vercel env vars); generated "
                         "integrations/* is never edited.")
            env_names = ["VITE_SUPABASE_URL", "VITE_SUPABASE_PUBLISHABLE_KEY",
                         "SUPABASE_URL", "SUPABASE_ANON_KEY"]
            return {"mode": "env_only", "env_names": env_names, "source_edits": [],
                    "needs_anon_key": True, "notes": notes}
        if archetype == "classic_spa":
            if det.get("client_hardcoded"):
                notes.append("Classic SPA with a hardcoded client — rewriting the URL + publishable "
                             "key literals in src/integrations/supabase/client.ts.")
                source_edits = ["src/integrations/supabase/client.ts"]
                return {"mode": "source_edit", "env_names": [], "source_edits": source_edits,
                        "needs_anon_key": True, "notes": notes}
            notes.append("Classic SPA reads import.meta.env — repoint via Vercel env vars.")
            env_names = ["VITE_SUPABASE_URL", "VITE_SUPABASE_PUBLISHABLE_KEY"]
            return {"mode": "env_only", "env_names": env_names, "source_edits": [],
                    "needs_anon_key": True, "notes": notes}
        notes.append("Unknown frontend archetype — repoint needs manual review.")
        return {"mode": "manual", "env_names": [], "source_edits": [],
                "needs_anon_key": False, "notes": notes}

    if backend == "custom_api":
        # Route the SPA's API calls through the user's OWN Vercel (same-origin `/api`) and let Vercel
        # rewrite to the external backend server-side. This is what actually works: a direct
        # browser→backend call hits CORS (why these apps carry a CORS proxy), whereas a same-origin
        # call proxied by Vercel doesn't — so the CORS proxy is dropped and the backend URL lives in
        # vercel.json, not the client bundle. The backend itself stays external / out of scope.
        urls = det.get("api_base_urls") or []
        env_vars = det.get("api_env_vars") or []
        cats: dict[str, list[str]] = {}
        for u in urls:
            cats.setdefault(_classify_api_url(u), []).append(u)
        backends = cats.get("backend", [])
        proxies = cats.get("proxy", [])
        # One rewrite per detected backend host → /api (or /api-N for extras). Path is preserved.
        rewrites = []
        for i, b in enumerate(backends):
            prefix = "/api" if i == 0 else f"/api-{i + 1}"
            rewrites.append({"source": f"{prefix}/:path*", "destination": f"{b.rstrip('/')}/:path*"})
        base_url = "/api"  # the app calls its own origin

        env_values: dict[str, str] = {}
        if "VITE_APP_ENV" in env_vars:
            env_values["VITE_APP_ENV"] = "production"
        for v in ("VITE_API_BASE_URL", "VITE_API_URL"):
            if v in env_vars:
                env_values[v] = base_url

        if backends:
            notes.append(f"Route API calls through your Vercel: set the base URL to {base_url} and add a "
                         "vercel.json rewrite → " + ", ".join(backends)
                         + " (same-origin, no CORS; backend stays external).")
        if proxies:
            notes.append("Delete the CORS proxy — the Vercel rewrite replaces it: " + ", ".join(proxies) + ".")
        if cats.get("dev"):
            notes.append("Dev/localhost URL(s) unused once VITE_APP_ENV=production: "
                         + ", ".join(cats["dev"]) + ".")
        if cats.get("analytics"):
            notes.append("Analytics/telemetry — leave as-is (not a backend): "
                         + ", ".join(cats["analytics"]) + ".")
        if len(backends) > 1:
            notes.append("Multiple backends detected — extra rewrites use /api-2, /api-3…; confirm the mapping.")

        common = {"env_values": env_values, "vercel_rewrites": rewrites, "drop_cors_proxy": proxies,
                  "needs_anon_key": False, "notes": notes}
        if backends and env_vars:
            notes.insert(0, "Repoint on Vercel — no source edit. Set "
                         + "; ".join(f"{k}={v}" for k, v in env_values.items())
                         + " and add the vercel.json rewrite below.")
            return {"mode": "env_only", "env_names": env_vars, "source_edits": [], **common}
        if backends:
            notes.insert(0, f"Set the API base to {base_url} in src/config/environments.ts and add the "
                         "vercel.json rewrite below (the app has no env override to use).")
            return {"mode": "manual", "env_names": [], "source_edits": ["src/config/environments.ts"], **common}
        notes.append("No external backend URL detected — nothing to route.")
        return {"mode": "manual", "env_names": [], "source_edits": ["src/config/environments.ts"], **common}

    notes.append("No backend detected — nothing to repoint.")
    return {"mode": "noop", "env_names": [], "source_edits": [],
            "needs_anon_key": False, "notes": notes}


def oauth_checklist(det: dict, target: dict) -> list[str]:
    """Human follow-ups Codemod can't safely automate (OAuth + auth-lib swap). Precise, per-target."""
    ref = target.get("supabase_ref") or "<your-project-ref>"
    items = [
        "Replace any `@lovable.dev/cloud-auth-js` (or `lovable`-auth) imports with "
        "`@supabase/supabase-js` — Lovable's auth shim 404s off-platform.",
        f"Supabase → Authentication → Providers: enable the providers you use and set the callback "
        f"URL to https://{ref}.supabase.co/auth/v1/callback.",
        "Google Cloud console → OAuth client: add your Vercel domain to Authorized JavaScript "
        f"origins and https://{ref}.supabase.co/auth/v1/callback to Authorized redirect URIs.",
        "Confirm the service-role/secret key is NOT present in any frontend artifact; rotate it if "
        "it ever leaked into the repo.",
    ]
    return items


class MigrationCodemodEngine(run_engine.RunEngine):
    runtime = "migration_codemod"

    def execute(self, db: Session, run: AgentRun) -> run_engine.RunOutcome:
        from . import run_stream
        from .coding_agent_runner import RunEventWriter

        params = run.engine_input or {}
        mig = (
            db.query(Migration).filter(Migration.id == params.get("migration_id")).first()
            if params.get("migration_id") else None
        )
        if mig is None:
            return run_engine.RunOutcome(
                status="failed", outcome="migration_codemod run has no resolvable migration_id")

        repo_id = run.repository_id
        writer = RunEventWriter(db, run, repo_id=repo_id)
        writer.record_kickoff(f"Codemod: {mig.source_repo}")

        def emit(text: str) -> None:
            try:
                run_stream.publish(str(run.id),
                                   {"type": "text_delta", "run_id": str(run.id), "text": text},
                                   repo_id=repo_id)
            except Exception:
                pass

        def done(note: str, artifacts: Optional[dict] = None) -> run_engine.RunOutcome:
            emit(note + "\n")
            mig.current_stage = "codemod"
            mig.status = "running"
            mig.stages = {**(mig.stages or {}),
                          "codemod": {"status": "done", "run_id": str(run.id),
                                      "note": note, "artifacts": artifacts or {}}}
            db.commit()
            writer.write(type="message", role="assistant", preview=note[:_PREVIEW_MAX], payload=artifacts)
            return run_engine.RunOutcome(status="completed", outcome=note[:2000], detail=artifacts or {})

        def fail(reason: str, msg: str) -> run_engine.RunOutcome:
            emit(msg + "\n")
            writer.write(type="error", role="system", is_error=True, preview=msg[:_PREVIEW_MAX])
            mig.status = "blocked"
            mig.stages = {**(mig.stages or {}),
                          "codemod": {"status": "blocked", "run_id": str(run.id),
                                      "reason": reason, "message": msg}}
            db.commit()
            return run_engine.RunOutcome(status="failed", outcome=msg[:2000], detail={"reason": reason})

        det = mig.detected or {}
        target = dict(mig.target or {})
        if not target:
            return fail("no_target", "No target yet — run Provision before Codemod.")

        plan = plan_codemod(det, target)
        checklist = oauth_checklist(det, target) if det.get("backend") == "supabase" else []
        emit("Codemod plan: " + "; ".join(plan["notes"]) + "\n")

        # apply_mode governs whether Codemod TOUCHES the repo/Vercel (accountability: no unconfirmed
        # source/config change). 'guided' (DEFAULT) hands the change-set to the user and mutates
        # nothing; 'assisted' actually applies it (set Vercel env vars / rewrite + push a review branch,
        # no --force clobber). manual/noop have nothing to auto-apply regardless.
        apply_mode = (params.get("apply_mode") or "guided").lower()
        if apply_mode != "assisted" or plan["mode"] in ("noop", "manual"):
            head = plan["notes"][0] if plan["notes"] else "Nothing to repoint."
            note = head if plan["mode"] in ("noop", "manual") else \
                "Guided mode — nothing was changed. Apply this change-set yourself: " + head
            return done(note, artifacts={"plan": plan, "oauth_checklist": checklist,
                                         "apply_mode": "guided" if apply_mode != "assisted" else apply_mode})

        # From here (env_only / source_edit) we repoint to the new project → need its publishable key.
        try:
            creds = json.loads(decrypt_secret(mig.target_secrets_enc) or "{}") if mig.target_secrets_enc else {}
        except Exception:
            creds = {}
        url = target.get("supabase_url") or det.get("supabase_url")
        ref = target.get("supabase_ref")
        anon = None
        if plan["needs_anon_key"]:
            mgmt = creds.get("supabase_mgmt_token")
            if not (mgmt and ref):
                return fail("no_creds", "Need the Supabase Management token + target ref to fetch the "
                                        "new project's publishable key — set target credentials + Provision first.")
            try:
                anon = supabase_mgmt.anon_key(supabase_mgmt.get_api_keys(mgmt, ref))
            except Exception as e:
                return fail("keys_unavailable",
                            f"Couldn't read the target project's API keys ({e}). If it's still "
                            "provisioning, wait for ACTIVE_HEALTHY and retry.")
            if not anon:
                return fail("keys_unavailable",
                            "The target project has no publishable/anon key yet (still provisioning?). Retry shortly.")

        # ── ENV-ONLY (TanStack / env-reading Classic): set Vercel env vars via the API, no VM ──
        if plan["mode"] == "env_only":
            vercel_token = creds.get("vercel_token")
            project_id = target.get("vercel_project_id")
            if not (vercel_token and project_id):
                return fail("no_vercel", "Missing the Vercel token / project — run Provision first.")
            values = {"VITE_SUPABASE_URL": url, "SUPABASE_URL": url,
                      "VITE_SUPABASE_PUBLISHABLE_KEY": anon, "VITE_SUPABASE_ANON_KEY": anon,
                      "SUPABASE_ANON_KEY": anon}
            team_id = creds.get("vercel_team_id")
            done_vars = []
            for name in plan["env_names"]:
                val = values.get(name)
                if not val:
                    continue
                try:
                    vercel_client.set_env(vercel_token, project_id, name, val, team_id=team_id)
                    done_vars.append(name)
                except Exception as e:
                    return fail("vercel_error", f"Failed to set Vercel env {name}: {e}")
            emit(f"Set Vercel env vars: {', '.join(done_vars)}\n")
            return done(f"Repointed via Vercel env vars ({', '.join(done_vars)}) → {url}. "
                        "OAuth/auth-lib follow-ups below.",
                        artifacts={"plan": plan, "env_set": done_vars, "oauth_checklist": checklist})

        # ── SOURCE EDIT (Classic SPA, hardcoded client): rewrite client.ts in a VM, push a branch ──
        if not freestyle_client.is_enabled():
            return fail("vm_disabled", "The Freestyle VM service isn't configured (FREESTYLE_SERVICE_URL) "
                                       "— the source-edit repoint needs it.")
        try:
            owner, name, _ = parse_source_repo(mig.source_repo)
            repo_url = f"https://github.com/{owner}/{name}.git"
        except SourceParseError as e:
            return fail("bad_repo", f"Can't derive a GitHub repo URL from {mig.source_repo!r}: {e}")

        try:
            gh = github_install.workspace_token(db, run.workspace_id) if run.workspace_id else None
            git_token = gh[0] if gh else None
        except Exception:
            git_token = None

        path = plan["source_edits"][0]
        original = github_scan._file(owner, name, path, det.get("source_ref") or "main", git_token)
        if original is None:
            return fail("file_missing", f"Couldn't read {path} from the source repo to rewrite it.")
        rewritten = rewrite_client_ts(original, url, anon)
        if rewritten == original:
            emit(f"No hardcoded literals matched in {path} — the client may already read env vars.\n")
        b64 = base64.b64encode(rewritten.encode()).decode()

        commands = [
            'git config user.email "migrator@atlas.dev" && git config user.name "atlas-migrator"',
            f"echo '{b64}' | base64 -d > {path}",
            f"git checkout -B {CODEMOD_BRANCH}",
            f'git add -A && git commit -m "chore(migrate): repoint Supabase client to target project (atlas)"',
            f"git push -u origin {CODEMOD_BRANCH} --force-with-lease",
        ]
        emit(f"Rewriting {path} in a VM and pushing review branch {CODEMOD_BRANCH} (assisted mode)…\n")
        res = freestyle_client.run_commands(repo_url=repo_url, commands=commands, git_token=git_token)
        if res is None:
            return fail("vm_error", "Couldn't reach the VM service to run the Codemod commands.")
        for cr in res.get("results", []):
            emit(f"$ {cr.get('command')}  [exit {cr.get('exitCode')}]\n")
            tail = (cr.get("stderr") or cr.get("stdout") or "")[-400:]
            if tail:
                emit(tail + "\n")
        if not res.get("ok"):
            failing = next((c for c in res.get("results", []) if c.get("exitCode")), None)
            step = failing.get("command") if failing else "a step"
            detail = (failing.get("stderr") or failing.get("stdout") or "")[-400:] if failing else ""
            return fail("codemod_failed", f"Codemod failed at `{step}`. {detail}")

        return done(f"Repointed {path} → {url} and pushed branch {CODEMOD_BRANCH}. "
                    "Deploy that branch next; OAuth/auth-lib follow-ups below.",
                    artifacts={"plan": plan, "branch": CODEMOD_BRANCH, "file": path,
                               "oauth_checklist": checklist})


register = run_engine.register(MigrationCodemodEngine())
