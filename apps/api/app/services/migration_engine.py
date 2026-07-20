"""Migration-family RunEngines — Detect (spec v3, doc 06e914ee).

``MigrationDetectEngine`` (runtime ``migration_detect``) is the first, read-only stage: it
classifies a Lovable repo on the two-axis matrix (frontend archetype × backend type), the
Situation A/B fork (own Supabase vs Lovable Cloud), the Supabase key scheme, and which Supabase
services are used — then advances the ``Migration`` row and, for Situation B (Lovable Cloud),
leaves it ``blocked`` at the credential/access gate for a human to Connect Supabase.

Detect is deterministic (no LLM / no API key) and read-only: it fetches a handful of key files
via the GitHub API + raw endpoints. The Freestyle VM is reserved for the later command-executing
stages (Transfer/Codemod/Deploy), so this stage stays a cheap classifier.

Self-registers on the RunEngine port so neither the API process nor the Celery worker edits
``run_engine.py``; both import this module (the migration router + ``tasks.agent_tasks``).

Follow-up (not in this slice): private source repos need the workspace's connected-GitHub token;
today Detect fetches unauthenticated (public repos) or with ``settings.GITHUB_TOKEN`` when set.
"""

from __future__ import annotations

import json
import logging
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun
from ..models.migration import Migration
from . import run_engine

logger = logging.getLogger(__name__)

_PREVIEW_MAX = 2000
GITHUB_API = "https://api.github.com"
GITHUB_RAW = "https://raw.githubusercontent.com"

# Files whose contents Detect inspects (fetched via raw when present in the tree).
_INTEREST = (
    "package.json",
    "index.html",
    ".lovable/project.json",
    "supabase/config.toml",
    "src/integrations/supabase/client.ts",
    "src/integrations/supabase/client.server.ts",
    "src/config/environments.ts",
    ".env",
)


def _gh_headers() -> dict:
    from ..core.config import settings
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "atlas-migration"}
    token = getattr(settings, "GITHUB_TOKEN", "") or ""
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def parse_source_repo(source_repo: str) -> tuple[str, str, Optional[str]]:
    """Normalize ``owner/name``, a github URL, or ``owner/name#branch`` → (owner, name, ref)."""
    s = (source_repo or "").strip()
    ref = None
    if "#" in s:
        s, ref = s.split("#", 1)
    s = s.removeprefix("https://github.com/").removeprefix("http://github.com/")
    s = s.removeprefix("git@github.com:").removesuffix(".git").strip("/")
    parts = [p for p in s.split("/") if p]
    if len(parts) < 2:
        raise ValueError(f"could not parse a github owner/name from {source_repo!r}")
    return parts[0], parts[1], (ref or None)


def _fetch_repo(owner: str, name: str, ref: Optional[str]) -> tuple[set[str], dict, str]:
    """Return (paths, files, resolved_ref) for the repo: the full tree path set + the contents
    of the interesting files that exist. Raises on an unreachable repo (private/no-auth/404)."""
    headers = _gh_headers()
    with httpx.Client(timeout=20.0, headers=headers, follow_redirects=True) as client:
        resolved_ref = ref
        if not resolved_ref:
            r = client.get(f"{GITHUB_API}/repos/{owner}/{name}")
            r.raise_for_status()
            resolved_ref = r.json().get("default_branch") or "main"
        tree = client.get(
            f"{GITHUB_API}/repos/{owner}/{name}/git/trees/{resolved_ref}",
            params={"recursive": "1"},
        )
        tree.raise_for_status()
        paths = {n.get("path", "") for n in (tree.json().get("tree") or []) if n.get("type") == "blob"}
        files: dict[str, str] = {}
        for path in _INTEREST:
            if path not in paths:
                continue
            raw = client.get(f"{GITHUB_RAW}/{owner}/{name}/{resolved_ref}/{path}")
            if raw.status_code == 200:
                files[path] = raw.text
    return paths, files, resolved_ref


def _json_field(blob: str, key: str) -> str:
    try:
        return str(json.loads(blob).get(key, "") or "")
    except Exception:
        return ""


def classify(paths: set[str], files: dict) -> dict:
    """Deterministic classification from the fetched tree + files (the 3-sample rules)."""
    pkg = files.get("package.json", "")
    pkg_name = _json_field(pkg, "name")
    index_html = files.get("index.html", "")
    client_ts = files.get("src/integrations/supabase/client.ts", "")
    client_server = files.get("src/integrations/supabase/client.server.ts", "")
    env = files.get(".env", "")

    # ── Frontend archetype + era ──────────────────────────────────────────────
    lovable_template = _json_field(files.get(".lovable/project.json", ""), "template")
    is_tanstack = ("tanstack" in (lovable_template or "").lower()) or ("@tanstack/react-start" in pkg)
    is_classic = (
        pkg_name == "vite_react_shadcn_ts"
        or "lovable-tagger" in pkg
        or "cdn.gpteng.co" in index_html
    )
    archetype = "tanstack_ssr" if is_tanstack else ("classic_spa" if is_classic else "unknown")
    era = "current" if any(p.startswith(".lovable/") for p in paths) else "legacy"

    # ── Backend type ─────────────────────────────────────────────────────────
    has_supabase = (
        any(p.startswith("supabase/") for p in paths)
        or any(p.startswith("src/integrations/supabase/") for p in paths)
        or "@supabase/supabase-js" in pkg
    )
    has_custom_api = "src/config/environments.ts" in paths or "src/utils/apiClient.ts" in paths
    backend = "supabase" if has_supabase else ("custom_api" if has_custom_api else "none")

    result = {"archetype": archetype, "era": era, "backend": backend}

    if backend == "supabase":
        # Situation A/B heuristic — Lovable Cloud client code references "Lovable Cloud".
        blob = client_ts + client_server
        result["situation"] = "lovable_cloud" if "Lovable Cloud" in blob else "own"
        # Key scheme.
        keyish = env + client_ts + client_server
        if "sb_publishable_" in keyish or "sb_secret_" in keyish:
            result["key_scheme"] = "new"
        elif "eyJ" in keyish:  # a JWT (legacy anon/service_role)
            result["key_scheme"] = "legacy"
        else:
            result["key_scheme"] = "unknown"
        # Whether the generated client hardcodes creds (classic) vs reads env (new template).
        result["client_hardcoded"] = "createClient(" in client_ts and "import.meta.env" not in client_ts
        # Services actually used.
        result["services"] = {
            "edge_functions": any(p.startswith("supabase/functions/") for p in paths),
            "migrations": any(p.startswith("supabase/migrations/") for p in paths),
            "storage": any("supabase.storage" in f or "storage.objects" in f for f in files.values()),
        }
        # Situation B (or unknown) needs extraction credentials before we can migrate data.
        result["needs_credentials"] = result["situation"] != "own"
    elif backend == "custom_api":
        result["needs_credentials"] = False
        result["notes"] = "Custom external API — repoint hardcoded base URL; backend out of scope."
    else:
        result["needs_credentials"] = False

    return result


def _summary(det: dict) -> str:
    bits = [f"archetype={det.get('archetype')}", f"backend={det.get('backend')}"]
    if det.get("backend") == "supabase":
        bits += [f"situation={det.get('situation')}", f"keys={det.get('key_scheme')}"]
    tail = " — needs credentials (Connect Supabase)" if det.get("needs_credentials") else ""
    return "Detected " + ", ".join(bits) + tail


class MigrationDetectEngine(run_engine.RunEngine):
    runtime = "migration_detect"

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
                status="failed", outcome="migration_detect run has no resolvable migration_id")

        repo_id = run.repository_id
        writer = RunEventWriter(db, run, repo_id=repo_id)
        writer.record_kickoff(f"Detect: {mig.source_repo}")

        def emit(text: str) -> None:
            try:
                run_stream.publish(
                    str(run.id),
                    {"type": "text_delta", "run_id": str(run.id), "text": text},
                    repo_id=repo_id,
                )
            except Exception:  # streaming is best-effort; the persisted rows are the record
                pass

        try:
            owner, name, ref = parse_source_repo(mig.source_repo)
        except ValueError as e:
            writer.write(type="error", role="system", is_error=True, preview=str(e))
            return run_engine.RunOutcome(status="failed", outcome=str(e))

        emit(f"Scanning {owner}/{name}…\n")
        try:
            paths, files, resolved_ref = _fetch_repo(owner, name, ref)
        except httpx.HTTPStatusError as e:
            code = e.response.status_code if e.response is not None else "?"
            msg = (f"Could not read {owner}/{name} (HTTP {code}). If it's private, connect GitHub "
                   f"so Detect can authenticate.")
            emit(msg + "\n")
            writer.write(type="error", role="system", is_error=True, preview=msg)
            mig.status = "blocked"
            (mig.stages or {}).setdefault("detect", {})
            mig.stages = {**(mig.stages or {}), "detect": {"status": "blocked", "run_id": str(run.id), "error": msg}}
            db.commit()
            return run_engine.RunOutcome(status="failed", outcome=msg)
        except Exception as e:  # network/parse — surface, don't crash the worker
            msg = f"Detect could not scan {owner}/{name}: {e}"
            writer.write(type="error", role="system", is_error=True, preview=msg[:_PREVIEW_MAX])
            return run_engine.RunOutcome(status="failed", outcome=msg[:2000])

        emit(f"Fetched {len(paths)} paths; classifying…\n")
        det = classify(paths, files)
        det["source_ref"] = resolved_ref
        summary = _summary(det)
        emit(summary + "\n")

        needs_creds = bool(det.get("needs_credentials"))
        mig.detected = det
        mig.current_stage = "detect"
        mig.status = "blocked" if needs_creds else "running"
        mig.stages = {
            **(mig.stages or {}),
            "detect": {"status": "done", "run_id": str(run.id), "artifacts": det},
        }
        db.commit()

        writer.write(type="message", role="assistant", preview=summary[:_PREVIEW_MAX], payload=det)
        return run_engine.RunOutcome(status="completed", outcome=summary[:2000], detail={"detected": det})


register = run_engine.register(MigrationDetectEngine())
