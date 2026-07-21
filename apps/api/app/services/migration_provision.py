"""migration_provision — create the migration's TARGET infrastructure via APIs (spec v3 Provision).

API-only, NO VM. Creates a Vercel project (Vercel API) and the Supabase target:
- Situation A (own Supabase): the target IS the app's existing project (captured by Detect).
- Situation B (Lovable Cloud): create a NEW managed Supabase project on the user's account via
  the Supabase Management API (async — returns a ref, healthy in a few minutes; Transfer waits).

Idempotent: reuses an existing Vercel project of the same name, and skips Supabase creation once
``target.supabase_ref`` is set. Credentials are read from the migration's encrypted
``target_secrets_enc`` at execution time (NFR-4); the generated DB password is stored back there
(encrypted) for Transfer, never in ``target`` (which the API returns).
"""

from __future__ import annotations

import json
import logging
import re
import secrets as _secrets

import httpx
from sqlalchemy.orm import Session

from ..core.crypto import decrypt_secret, encrypt_secret
from ..models.agent_trace import AgentRun
from ..models.migration import Migration
from . import run_engine, supabase_mgmt, vercel_client

logger = logging.getLogger(__name__)

_PREVIEW_MAX = 2000


def _vercel_name(source_repo: str) -> str:
    """A URL/name-safe slug from the repo (lowercase, alphanumeric + hyphens)."""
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

        target = dict(mig.target or {})

        # ── Vercel project (idempotent) ─────────────────────────────────────────
        name = _vercel_name(mig.source_repo)
        team_id = creds.get("vercel_team_id")
        if not target.get("vercel_project_id"):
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
            except Exception as e:
                return fail("vercel_error", f"Vercel provisioning failed: {e}")
            target["vercel_project_id"] = proj.get("id")
            target["vercel_project_name"] = proj.get("name")
            emit(f"Vercel project ready: {proj.get('name')}\n")
            # Persist the Vercel target now so a later Supabase failure can't lose it.
            mig.target = dict(target)
            db.commit()

        # ── Supabase target ─────────────────────────────────────────────────────
        if det.get("backend") == "supabase" and not target.get("supabase_ref"):
            if det.get("situation") == "own":
                target["supabase_ref"] = det.get("supabase_ref")
                target["supabase_url"] = det.get("supabase_url")
                emit(f"Supabase target = your existing project ({det.get('supabase_ref') or 'ref unknown'}).\n")
            else:
                mgmt = creds.get("supabase_mgmt_token")
                if not mgmt:
                    target["supabase_pending"] = True
                    emit("Situation B: provide a Supabase Management token + org (target credentials) "
                         "to create the new project.\n")
                else:
                    try:
                        org = creds.get("supabase_org")
                        if not org:
                            orgs = supabase_mgmt.list_organizations(mgmt)
                            if len(orgs) == 1:
                                org = orgs[0].get("id")
                        if not org:
                            target["supabase_pending"] = True
                            emit("Multiple (or no) Supabase orgs found — specify the org in target credentials.\n")
                        else:
                            db_pass = creds.get("db_pass") or _secrets.token_urlsafe(24)
                            region = creds.get("supabase_region") or supabase_mgmt.DEFAULT_REGION
                            emit(f"Creating Supabase project “{name}” in org {org} ({region})…\n")
                            proj = supabase_mgmt.create_project(
                                mgmt, organization_id=org, name=name, db_pass=db_pass, region=region)
                            ref = proj.get("id") or proj.get("ref")
                            target["supabase_ref"] = ref
                            target["supabase_url"] = f"https://{ref}.supabase.co" if ref else None
                            target["supabase_status"] = proj.get("status") or "provisioning"
                            target.pop("supabase_pending", None)
                            # Stash the generated DB password (encrypted) for Transfer.
                            creds["db_pass"] = db_pass
                            mig.target_secrets_enc = encrypt_secret(json.dumps(creds))
                            emit(f"Supabase project created: {ref} (provisioning; healthy in a few minutes).\n")
                    except httpx.HTTPStatusError as e:
                        code = e.response.status_code if e.response is not None else "?"
                        return fail("supabase_error",
                                    f"Supabase Management API error ({code}) creating the project. "
                                    f"Check the token/org and retry.")
                    except Exception as e:
                        return fail("supabase_error", f"Supabase project creation failed: {e}")

        mig.target = target
        mig.current_stage = "provision"
        mig.status = "running"
        mig.stages = {**(mig.stages or {}),
                      "provision": {"status": "done", "run_id": str(run.id), "artifacts": target}}
        db.commit()

        summary = f"Provisioned Vercel project “{target.get('vercel_project_name')}”"
        if target.get("supabase_ref"):
            summary += f"; Supabase target {target['supabase_ref']}"
        elif target.get("supabase_pending"):
            summary += "; Supabase target pending"
        writer.write(type="message", role="assistant", preview=summary[:_PREVIEW_MAX], payload=target)
        return run_engine.RunOutcome(status="completed", outcome=summary[:2000], detail={"target": target})


register = run_engine.register(MigrationProvisionEngine())
