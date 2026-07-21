"""migration_provision — create the migration's TARGET infrastructure via APIs (spec v3 Provision).

API-only, NO VM: this stage never touches the app's code. It creates a Vercel project (using the
user's Vercel token) and records the Supabase target. For Situation A the Supabase target is the
app's OWN existing project (captured by Detect). Situation B — creating a fresh managed Supabase
project via the Management API — is the next increment (left pending here).

Idempotent: re-running reuses an existing Vercel project of the same name. Credentials are read
from the migration's encrypted ``target_secrets_enc`` at execution time (NFR-4) — never persisted
in plaintext or in ``engine_input``.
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
from . import run_engine, vercel_client

logger = logging.getLogger(__name__)

_PREVIEW_MAX = 2000


def _vercel_name(source_repo: str) -> str:
    """A Vercel-safe project name from the repo (lowercase, alphanumeric + hyphens)."""
    base = source_repo.rstrip("/").split("/")[-1].removesuffix(".git").lower()
    name = re.sub(r"[^a-z0-9-]", "-", base).strip("-")[:100]
    return name or "migrated-app"


class MigrationProvisionEngine(run_engine.RunEngine):
    runtime = "migration_provision"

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
                status="failed", outcome="migration_provision run has no resolvable migration_id")

        repo_id = run.repository_id
        writer = RunEventWriter(db, run, repo_id=repo_id)
        writer.record_kickoff(f"Provision: {mig.source_repo}")

        def emit(text: str) -> None:
            try:
                run_stream.publish(str(run.id),
                                   {"type": "text_delta", "run_id": str(run.id), "text": text},
                                   repo_id=repo_id)
            except Exception:
                pass

        def fail(reason: str, msg: str) -> run_engine.RunOutcome:
            emit(msg + "\n")
            writer.write(type="error", role="system", is_error=True, preview=msg[:_PREVIEW_MAX])
            mig.status = "blocked"
            mig.stages = {**(mig.stages or {}),
                          "provision": {"status": "blocked", "run_id": str(run.id),
                                        "reason": reason, "message": msg}}
            db.commit()
            return run_engine.RunOutcome(status="failed", outcome=msg[:2000], detail={"reason": reason})

        det = mig.detected or {}
        try:
            creds = json.loads(decrypt_secret(mig.target_secrets_enc) or "{}") if mig.target_secrets_enc else {}
        except Exception:
            creds = {}
        vercel_token = creds.get("vercel_token")
        if not vercel_token:
            return fail("missing_vercel_token",
                        "Provide a Vercel access token (Provision → target credentials) so we can "
                        "create the target project.")

        # ── Vercel project (idempotent) ─────────────────────────────────────────
        name = _vercel_name(mig.source_repo)
        team_id = creds.get("vercel_team_id")
        emit(f"Provisioning Vercel project “{name}”…\n")
        try:
            existing = vercel_client.find_project(vercel_token, name, team_id)
            proj = existing or vercel_client.create_project(
                vercel_token, name,
                framework=("vite" if det.get("archetype") == "classic_spa" else None),
                team_id=team_id,
            )
        except httpx.HTTPStatusError as e:
            code = e.response.status_code if e.response is not None else "?"
            return fail("vercel_error",
                        f"Vercel API error ({code}) creating the project. Check the token/team and retry.")
        except Exception as e:  # network/other
            return fail("vercel_error", f"Vercel provisioning failed: {e}")

        target = {"vercel_project_id": proj.get("id"), "vercel_project_name": proj.get("name")}
        emit(f"Vercel project ready: {proj.get('name')}\n")

        # ── Supabase target ─────────────────────────────────────────────────────
        if det.get("backend") == "supabase":
            if det.get("situation") == "own":
                target["supabase_ref"] = det.get("supabase_ref")
                target["supabase_url"] = det.get("supabase_url")
                emit(f"Supabase target = your existing project ({det.get('supabase_ref') or 'ref unknown'}).\n")
            else:
                target["supabase_pending"] = True
                emit("Situation B: creating a new managed Supabase project isn't wired yet — "
                     "Supabase target left pending (Transfer will need it).\n")

        mig.target = target
        mig.current_stage = "provision"
        mig.status = "running"
        mig.stages = {**(mig.stages or {}),
                      "provision": {"status": "done", "run_id": str(run.id), "artifacts": target}}
        db.commit()

        summary = f"Provisioned Vercel project “{proj.get('name')}”"
        if target.get("supabase_ref"):
            summary += f"; Supabase target {target['supabase_ref']}"
        writer.write(type="message", role="assistant", preview=summary[:_PREVIEW_MAX], payload=target)
        return run_engine.RunOutcome(status="completed", outcome=summary[:2000], detail={"target": target})


register = run_engine.register(MigrationProvisionEngine())
