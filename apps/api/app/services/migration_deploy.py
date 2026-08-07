"""migration_deploy — deploy the repointed app to Vercel + smoke-test it (spec v3 Deploy + verify).

The last pipeline stage. It ships the Codemod output to the migration's Vercel project and checks
it boots, then hands the go-live vs rollback decision to a human.

Deploy path is the Vercel CLI run inside a Freestyle VM (``freestyle_client.run_commands``): clone
the repo at the Codemod branch (``atlas/migrate`` when a source-edit happened, else the source
default branch), ``vercel deploy`` the working tree to the EXISTING project (linked non-interactively
via ``VERCEL_ORG_ID`` + ``VERCEL_PROJECT_ID`` env — no Vercel↔GitHub app needed, no interactive
link). The CLI blocks until the build finishes and prints the deployment URL, which we smoke-test
(HTTP boots) and record.

- A plain ``deploy`` run targets a PREVIEW deployment (safe — never touches the production alias).
- ``go-live`` (human-gated) re-runs with ``target=production`` (``vercel deploy --prod``).
- ``rollback`` (human-gated) records the decision; the previous production alias is unchanged, so
  rollback is "don't promote" (plus the dashboard's instant-rollback for an already-live alias).

The deeper smoke checks (sign-in, an RLS-gated query, a storage read, OAuth) need app-specific
flows/credentials + a headless browser — out of scope for this slice; we verify the deployment
boots (HTTP < 500) and surface the rest as a human checklist. The Vercel token rides in VM env as
``$VERCEL_TOKEN`` so it never appears in a command string / log.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from ..core.crypto import decrypt_secret
from ..models.agent_trace import AgentRun
from ..models.migration import Migration
from . import freestyle_client, github_install, run_engine, vercel_client
from .migration_engine import SourceParseError, parse_source_repo

logger = logging.getLogger(__name__)

_PREVIEW_MAX = 2000
_DEPLOY_TIMEOUT_MS = 600_000  # `vercel deploy` blocks through the build; give it room.


def deploy_ref(mig: Migration) -> str:
    """The git ref to deploy: the Codemod branch when a source-edit pushed one, else the source
    default branch. Pure/testable."""
    codemod = (mig.stages or {}).get("codemod", {}) or {}
    branch = (codemod.get("artifacts") or {}).get("branch")
    return branch or (mig.detected or {}).get("source_ref") or "main"


def build_deploy_commands(ref: str, default_ref: str, *, production: bool) -> list[str]:
    """VM command list: ensure the CLI, check out the deploy ref if it isn't the default, deploy.
    Pure/testable. The token is referenced as ``$VERCEL_TOKEN`` (env), never inlined."""
    cmds = ["npm install -g vercel >/dev/null 2>&1 && vercel --version"]
    if ref and ref != default_ref:
        cmds.append(f"git fetch origin {ref} && git checkout {ref}")
    prod = " --prod" if production else ""
    cmds.append(f'vercel deploy{prod} --yes --token "$VERCEL_TOKEN"')
    return cmds


def parse_deploy_url(stdout: str) -> Optional[str]:
    """Extract the deployment URL the Vercel CLI prints (the last *.vercel.app URL). Pure/testable."""
    urls = re.findall(r"https://[^\s'\"]+\.vercel\.app[^\s'\"]*", stdout or "")
    return urls[-1].rstrip(".,)") if urls else None


def smoke_ok(status_code: int) -> bool:
    """A deployment "boots" if it answers with any non-server-error status (a 401 auth wall still
    means the app is up). Pure/testable."""
    return 0 < status_code < 500


def smoke_checklist(det: dict) -> list[str]:
    """The verify steps we can't automate here — a precise human checklist (FR-9)."""
    items = ["Sign in works (email/password or your provider)."]
    if det.get("backend") == "supabase":
        items.append("One authenticated, RLS-gated query returns the caller's rows only.")
        if (det.get("services") or {}).get("storage"):
            items.append("One storage read (a public/authorized object) succeeds.")
    if (det.get("services") or {}).get("edge_functions"):
        items.append("An edge function responds (and its secrets are set on the target).")
    items.append("OAuth login round-trips (if used) — redirect URI matches the target callback.")
    return items


class MigrationDeployEngine(run_engine.RunEngine):
    runtime = "migration_deploy"

    def execute(self, db: Session, run: AgentRun) -> run_engine.RunOutcome:
        from . import run_stream
        from .coding_agent_runner import RunEventWriter

        params = run.engine_input or {}
        production = bool(params.get("production"))
        mig = (
            db.query(Migration).filter(Migration.id == params.get("migration_id")).first()
            if params.get("migration_id") else None
        )
        if mig is None:
            return run_engine.RunOutcome(
                status="failed", outcome="migration_deploy run has no resolvable migration_id")

        repo_id = run.repository_id
        writer = RunEventWriter(db, run, repo_id=repo_id)
        writer.record_kickoff(f"Deploy ({'production' if production else 'preview'}): {mig.source_repo}")

        def emit(text: str) -> None:
            try:
                run_stream.publish(str(run.id),
                                   {"type": "text_delta", "run_id": str(run.id), "text": text},
                                   repo_id=repo_id)
            except Exception:
                pass

        def done(note: str, artifacts: Optional[dict] = None) -> run_engine.RunOutcome:
            emit(note + "\n")
            mig.current_stage = "deploy"
            mig.status = "running"
            mig.stages = {**(mig.stages or {}),
                          "deploy": {"status": "done", "run_id": str(run.id),
                                     "note": note, "artifacts": artifacts or {}}}
            db.commit()
            writer.write(type="message", role="assistant", preview=note[:_PREVIEW_MAX], payload=artifacts)
            return run_engine.RunOutcome(status="completed", outcome=note[:2000], detail=artifacts or {})

        def fail(reason: str, msg: str) -> run_engine.RunOutcome:
            emit(msg + "\n")
            writer.write(type="error", role="system", is_error=True, preview=msg[:_PREVIEW_MAX])
            mig.status = "blocked"
            mig.stages = {**(mig.stages or {}),
                          "deploy": {"status": "blocked", "run_id": str(run.id),
                                     "reason": reason, "message": msg}}
            db.commit()
            return run_engine.RunOutcome(status="failed", outcome=msg[:2000], detail={"reason": reason})

        det = mig.detected or {}
        target = dict(mig.target or {})
        project_id = target.get("vercel_project_id")
        if not project_id:
            return fail("no_target", "No Vercel project yet — run Provision (and Codemod) first.")

        if not freestyle_client.is_enabled():
            return fail("vm_disabled", "The Freestyle VM service isn't configured (FREESTYLE_SERVICE_URL) "
                                       "— Deploy runs the Vercel CLI there.")

        try:
            creds = json.loads(decrypt_secret(mig.target_secrets_enc) or "{}") if mig.target_secrets_enc else {}
        except Exception:
            creds = {}
        vercel_token = creds.get("vercel_token")
        if not vercel_token:
            return fail("no_vercel_token", "Missing the Vercel token — set target credentials first.")

        # VERCEL_ORG_ID: the team id (team scope) or the user id (personal) — lets `vercel deploy`
        # link to the existing project non-interactively (with VERCEL_PROJECT_ID).
        org_id = creds.get("vercel_team_id")
        if not org_id:
            try:
                me = vercel_client.whoami(vercel_token) or {}
                org_id = me.get("id") or me.get("uid")
            except Exception:
                org_id = None
        if not org_id:
            return fail("no_org", "Couldn't resolve the Vercel org/team id — check the token.")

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

        default_ref = det.get("source_ref") or "main"
        ref = deploy_ref(mig)
        commands = build_deploy_commands(ref, default_ref, production=production)
        env = {"VERCEL_TOKEN": vercel_token, "VERCEL_ORG_ID": str(org_id), "VERCEL_PROJECT_ID": str(project_id)}

        emit(f"Deploying {owner}/{name}@{ref} to Vercel project {project_id} "
             f"({'production' if production else 'preview'})…\n")
        res = freestyle_client.run_commands(repo_url=repo_url, commands=commands, env=env,
                                            git_token=git_token,
                                            timeout_ms_per_command=_DEPLOY_TIMEOUT_MS)
        if res is None:
            return fail("vm_error", "Couldn't reach the VM service to run the Vercel deploy.")

        deploy_stdout = ""
        for cr in res.get("results", []):
            emit(f"$ {cr.get('command')}  [exit {cr.get('exitCode')}]\n")
            if "vercel deploy" in (cr.get("command") or ""):
                deploy_stdout = cr.get("stdout") or ""
            tail = (cr.get("stderr") or cr.get("stdout") or "")[-500:]
            if tail:
                emit(tail + "\n")

        if not res.get("ok"):
            failing = next((c for c in res.get("results", []) if c.get("exitCode")), None)
            step = failing.get("command") if failing else "a step"
            detail = (failing.get("stderr") or failing.get("stdout") or "")[-500:] if failing else ""
            return fail("deploy_failed", f"Deploy failed at `{step}`. {detail}")

        url = parse_deploy_url(deploy_stdout)
        if not url:
            return fail("no_url", "Deploy ran but no Vercel URL was found in the output — check the run stream.")

        # Smoke test: does it boot?
        smoke = {"url": url}
        try:
            r = httpx.get(url, follow_redirects=True, timeout=30.0)
            smoke["status"] = r.status_code
            smoke["boots"] = smoke_ok(r.status_code)
        except Exception as e:
            smoke["status"] = None
            smoke["boots"] = False
            smoke["error"] = str(e)[:200]

        target["vercel_url"] = url
        if production:
            target["vercel_production_url"] = url
        mig.target = target
        db.commit()

        boot_txt = ("boots ✓" if smoke.get("boots")
                    else f"did NOT boot (status {smoke.get('status')})")
        note = (f"Deployed {'to production' if production else 'a preview'}: {url} — {boot_txt}. "
                "Run the smoke checklist, then Go live / Rollback.")
        return done(note, artifacts={"url": url, "target": "production" if production else "preview",
                                     "smoke": smoke, "smoke_checklist": smoke_checklist(det)})


register = run_engine.register(MigrationDeployEngine())
