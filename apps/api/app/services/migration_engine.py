"""Migration-family RunEngines — Detect (spec v3, doc 06e914ee).

``MigrationDetectEngine`` (runtime ``migration_detect``) is the first, read-only stage: it
classifies a Lovable repo on the two-axis matrix (frontend archetype × backend type), the
Situation A/B fork (own Supabase vs Lovable Cloud), the Supabase key scheme, and which Supabase
services are used — then advances the ``Migration`` row and, for Situation B (Lovable Cloud),
leaves it ``blocked`` at the credential/access gate.

Detect is deterministic (no LLM / no API key) and read-only: it fetches a handful of key files
via the GitHub REST API, authenticating with the workspace's connected GitHub token
(``github_install.workspace_token``) so PRIVATE repos work — public repos work without one. The
Freestyle VM is reserved for the later command-executing stages (Transfer/Codemod/Deploy).

On failure it records a tiered ``reason`` the UI turns into a friendly, step-by-step panel:
``not_github`` (bad input), ``private_or_missing`` (404, no GitHub connected),
``no_access`` (404 with a token — repo not in the install), ``auth`` (401/403), ``error``.

Self-registers on the RunEngine port so neither the API process nor the Celery worker edits
``run_engine.py``.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun
from ..models.migration import Migration
from . import github_install, github_scan, run_engine

logger = logging.getLogger(__name__)

_PREVIEW_MAX = 2000
GITHUB_API = "https://api.github.com"

# Files whose contents Detect inspects (fetched when present in the tree).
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

_OWNER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*$")
_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")

# Concise per-reason blurb stored on the run/migration; the UI renders the rich step-by-step.
REASON_MESSAGE = {
    "not_github": (
        "That's not a GitHub repository. Paste the GitHub repo your Lovable project is connected "
        "to — e.g. your-org/your-app or https://github.com/your-org/your-app. (In Lovable: open "
        "the project → Settings → GitHub to find or connect it.)"
    ),
    "private_or_missing": (
        "We couldn't find {repo} on GitHub. If it's private, connect GitHub so the migrator can "
        "read it. If it's public, double-check the owner/name."
    ),
    "no_access": (
        "GitHub is connected, but we still can't see {repo}. Re-run the GitHub install and grant "
        "access to this repository (or check the owner/name)."
    ),
    "auth": (
        "GitHub authorization failed or expired. Reconnect GitHub in Settings, then retry."
    ),
    "empty_tree": (
        "We reached {repo} but couldn't read any files — the repo may be empty, or the connected "
        "GitHub token lacks contents access. Reconnect GitHub or double-check the repo, then retry."
    ),
    "error": "Detect couldn't read {repo} from GitHub. Please retry.",
}


class SourceParseError(Exception):
    """Raised when the source_repo isn't a parseable GitHub owner/repo."""


def parse_source_repo(source_repo: str) -> tuple[str, str, Optional[str]]:
    """Normalize ``owner/repo``, a github.com URL, or ``…#branch`` → (owner, name, ref).

    Rejects anything that isn't a GitHub repo (e.g. https://lovable.dev) with SourceParseError
    so Detect can show a precise message instead of querying a garbage path."""
    s = (source_repo or "").strip()
    if not s:
        raise SourceParseError("empty source")
    ref: Optional[str] = None
    if "#" in s:
        s, ref = s.split("#", 1)
    low = s.lower()
    if "://" in low:
        if "github.com/" not in low:
            raise SourceParseError("not a github.com URL")
        s = s[low.index("github.com/") + len("github.com/"):]
    elif low.startswith("git@github.com:"):
        s = s[len("git@github.com:"):]
    elif "github.com/" in low:
        s = s[low.index("github.com/") + len("github.com/"):]
    elif "." in s.split("/")[0]:
        # a bare host like "lovable.dev/…" (owner segment contains a dot) is not owner/repo
        raise SourceParseError("looks like a website, not a github owner/repo")
    s = s.removesuffix(".git").strip("/")
    parts = [p for p in s.split("/") if p]
    if len(parts) < 2:
        raise SourceParseError("expected owner/repo")
    owner, name = parts[0], parts[1].removesuffix(".git")
    if not _OWNER_RE.match(owner) or not _NAME_RE.match(name):
        raise SourceParseError("invalid github owner or repo name")
    return owner, name, (ref or None)


def _json_field(blob: str, key: str) -> str:
    try:
        return str(json.loads(blob).get(key, "") or "")
    except Exception:
        return ""


# Secrets Supabase injects into edge functions automatically — the user never provides these.
_SUPABASE_AUTO_ENV = {
    "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_DB_URL", "SUPABASE_PUBLISHABLE_KEY",
}


def _edge_secrets(files: dict) -> list:
    """Names of secrets the edge functions read via Deno.env.get(), minus the Supabase-auto ones —
    i.e. the third-party secrets the user must supply on the target (Stripe keys, etc.)."""
    names: set[str] = set()
    for path, content in files.items():
        if path.startswith("supabase/functions/") and content:
            for m in re.finditer(r"Deno\.env\.get\(\s*['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]", content):
                names.add(m.group(1))
    return sorted(n for n in names if n not in _SUPABASE_AUTO_ENV)


def classify(paths: set[str], files: dict) -> dict:
    """Deterministic classification from the fetched tree + files (the 3-sample rules)."""
    pkg = files.get("package.json", "")
    pkg_name = _json_field(pkg, "name")
    index_html = files.get("index.html", "")
    client_ts = files.get("src/integrations/supabase/client.ts", "")
    client_server = files.get("src/integrations/supabase/client.server.ts", "")
    env = files.get(".env", "")

    lovable_template = _json_field(files.get(".lovable/project.json", ""), "template")
    is_tanstack = ("tanstack" in (lovable_template or "").lower()) or ("@tanstack/react-start" in pkg)
    is_classic = (
        pkg_name == "vite_react_shadcn_ts"
        or "lovable-tagger" in pkg
        or "cdn.gpteng.co" in index_html
    )
    archetype = "tanstack_ssr" if is_tanstack else ("classic_spa" if is_classic else "unknown")
    era = "current" if any(p.startswith(".lovable/") for p in paths) else "legacy"

    has_supabase = (
        any(p.startswith("supabase/") for p in paths)
        or any(p.startswith("src/integrations/supabase/") for p in paths)
        or "@supabase/supabase-js" in pkg
    )
    has_custom_api = "src/config/environments.ts" in paths or "src/utils/apiClient.ts" in paths
    backend = "supabase" if has_supabase else ("custom_api" if has_custom_api else "none")

    result = {"archetype": archetype, "era": era, "backend": backend}

    if backend == "supabase":
        blob = client_ts + client_server
        result["situation"] = "lovable_cloud" if "Lovable Cloud" in blob else "own"
        keyish = env + client_ts + client_server
        if "sb_publishable_" in keyish or "sb_secret_" in keyish:
            result["key_scheme"] = "new"
        elif "eyJ" in keyish:
            result["key_scheme"] = "legacy"
        else:
            result["key_scheme"] = "unknown"
        result["client_hardcoded"] = "createClient(" in client_ts and "import.meta.env" not in client_ts
        result["services"] = {
            "edge_functions": any(p.startswith("supabase/functions/") for p in paths),
            "migrations": any(p.startswith("supabase/migrations/") for p in paths),
            "storage": any("supabase.storage" in f or "storage.objects" in f for f in files.values()),
        }
        # Source project ref/url — for Situation A this IS the migration target (their own project).
        config = files.get("supabase/config.toml", "")
        ref = ""
        pm = re.search(r'project_id\s*=\s*"([^"]+)"', config)
        if pm:
            ref = pm.group(1)
        um = re.search(r"https://([a-z0-9]+)\.supabase\.co", env + client_ts + client_server)
        if um and not ref:
            ref = um.group(1)
        result["supabase_ref"] = ref or None
        result["supabase_url"] = (f"https://{ref}.supabase.co" if ref else (um.group(0) if um else None))
        # Third-party secrets the edge functions need (user must supply on the target).
        result["edge_secrets"] = _edge_secrets(files) if result["services"]["edge_functions"] else []
        result["needs_credentials"] = result["situation"] != "own"
    elif backend == "custom_api":
        result["needs_credentials"] = False
        # Capture the hardcoded API base URL(s) so Codemod can repoint them (AC-29).
        envts = files.get("src/config/environments.ts", "")
        urls = re.findall(r"https?://[^\s\"'`)]+", envts)
        result["api_base_urls"] = sorted(set(urls))[:5]
        # Env-var overrides the app ALREADY supports → Codemod recommends an env-only repoint (set
        # these on Vercel, no source edit) instead of a manual URL hunt.
        result["api_env_vars"] = [v for v in ("VITE_APP_ENV", "VITE_API_BASE_URL", "VITE_API_URL")
                                  if v in envts]
        result["notes"] = "Custom external API — repoint via env var (or base URL); backend out of scope."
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

        def fail(reason: str, repo_label: str = "") -> run_engine.RunOutcome:
            msg = REASON_MESSAGE.get(reason, REASON_MESSAGE["error"]).format(repo=repo_label or "the repo")
            emit(msg + "\n")
            writer.write(type="error", role="system", is_error=True, preview=msg[:_PREVIEW_MAX])
            mig.status = "blocked"
            mig.stages = {**(mig.stages or {}),
                          "detect": {"status": "blocked", "run_id": str(run.id),
                                     "reason": reason, "message": msg}}
            db.commit()
            return run_engine.RunOutcome(status="failed", outcome=msg[:2000], detail={"reason": reason})

        # 1) Validate the input is a GitHub repo (before any network call).
        try:
            owner, name, ref = parse_source_repo(mig.source_repo)
        except SourceParseError:
            return fail("not_github")

        repo_label = f"{owner}/{name}"

        # 2) Resolve the workspace's GitHub token (App install or OAuth) so private repos work.
        token: Optional[str] = None
        try:
            tok = github_install.workspace_token(db, run.workspace_id) if run.workspace_id else None
            if tok:
                token = tok[0]
        except Exception:  # token resolution is best-effort; fall back to unauthenticated
            logger.debug("migration_detect: workspace_token failed", exc_info=True)

        # 3) Probe the repo — the status tells us which tiered reason to show. (GitHub returns 404
        # for a private repo you can't see, so 404 means "private, connect GitHub" when we have no
        # token, or "not in the install / typo" when we do.)
        emit(f"Scanning {repo_label}…\n")
        try:
            probe = httpx.get(f"{GITHUB_API}/repos/{owner}/{name}",
                              headers=github_scan._headers(token), timeout=20.0)
        except httpx.HTTPError as e:
            logger.debug("migration_detect probe failed: %s", e)
            return fail("error", repo_label)

        if probe.status_code == 404:
            return fail("no_access" if token else "private_or_missing", repo_label)
        if probe.status_code in (401, 403):
            return fail("auth", repo_label)
        if probe.status_code != 200:
            return fail("error", repo_label)

        resolved_ref = ref or probe.json().get("default_branch") or "main"
        paths = set(github_scan._tree(owner, name, resolved_ref, token))
        if not paths:
            # The repo probe succeeded but the tree came back empty — empty repo, or the token
            # can't read contents. Don't classify a blank tree into a misleading "unknown".
            return fail("empty_tree", repo_label)
        files: dict[str, str] = {}
        for path in _INTEREST:
            if path in paths:
                content = github_scan._file(owner, name, path, resolved_ref, token)
                if content is not None:
                    files[path] = content
        # Also fetch edge-function sources (bounded) to discover their required secret names.
        fn_paths = [p for p in sorted(paths)
                    if p.startswith("supabase/functions/") and p.endswith(".ts")][:12]
        for path in fn_paths:
            content = github_scan._file(owner, name, path, resolved_ref, token)
            if content is not None:
                files[path] = content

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
