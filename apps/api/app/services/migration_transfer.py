"""migration_transfer — apply the source schema to the target Supabase project in a Freestyle VM.

The first command-executing stage (spec v3 Transfer), Option B: it clones the repo ONCE into an
ephemeral Freestyle VM and runs the ``supabase`` CLI there (via freestyle_client.run_commands →
the /exec primitive).

- Situation A (own Supabase): the data already lives in the user's project → Transfer is a no-op.
- Situation B (Lovable Cloud → the project created in Provision): install the supabase CLI,
  ``supabase link`` to the target, ``supabase db push`` the repo's migrations, and deploy edge
  functions. SCHEMA-ONLY for now — moving DATA + auth.users needs source-DB access (pg_dump), a
  follow-up; and Lovable-Cloud repos whose migrations lack the base schema need the types.ts
  reconstruction (also a follow-up) — such a `db push` will fail and is surfaced clearly.

Cutover (flipping anything irreversible) stays a separate human gate; this stage only writes to the
freshly-created target.
"""

from __future__ import annotations

import json
import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..core.crypto import decrypt_secret
from ..models.agent_trace import AgentRun
from ..models.migration import Migration
from . import freestyle_client, github_install, run_engine
from .migration_engine import SourceParseError, parse_source_repo

logger = logging.getLogger(__name__)

_PREVIEW_MAX = 2000


class MigrationTransferEngine(run_engine.RunEngine):
    runtime = "migration_transfer"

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
                status="failed", outcome="migration_transfer run has no resolvable migration_id")

        repo_id = run.repository_id
        writer = RunEventWriter(db, run, repo_id=repo_id)
        writer.record_kickoff(f"Transfer: {mig.source_repo}")

        def emit(text: str) -> None:
            try:
                run_stream.publish(str(run.id),
                                   {"type": "text_delta", "run_id": str(run.id), "text": text},
                                   repo_id=repo_id)
            except Exception:
                pass

        def done(note: str, artifacts: Optional[dict] = None) -> run_engine.RunOutcome:
            emit(note + "\n")
            mig.current_stage = "transfer"
            mig.status = "running"
            mig.stages = {**(mig.stages or {}),
                          "transfer": {"status": "done", "run_id": str(run.id),
                                       "note": note, "artifacts": artifacts or {}}}
            db.commit()
            writer.write(type="message", role="assistant", preview=note[:_PREVIEW_MAX], payload=artifacts)
            return run_engine.RunOutcome(status="completed", outcome=note[:2000], detail=artifacts or {})

        def fail(reason: str, msg: str) -> run_engine.RunOutcome:
            emit(msg + "\n")
            writer.write(type="error", role="system", is_error=True, preview=msg[:_PREVIEW_MAX])
            mig.status = "blocked"
            mig.stages = {**(mig.stages or {}),
                          "transfer": {"status": "blocked", "run_id": str(run.id),
                                       "reason": reason, "message": msg}}
            db.commit()
            return run_engine.RunOutcome(status="failed", outcome=msg[:2000], detail={"reason": reason})

        det = mig.detected or {}
        target = mig.target or {}

        if det.get("backend") != "supabase":
            return done("Transfer skipped — no Supabase backend to migrate (custom API / none).")
        if det.get("situation") == "own":
            return done("Situation A — data already lives in your Supabase project; nothing to transfer.")

        # Situation B — apply schema to the newly-provisioned target project.
        if not freestyle_client.is_enabled():
            return fail("vm_disabled",
                        "The Freestyle VM service isn't configured (FREESTYLE_SERVICE_URL) — Transfer "
                        "needs it to run the Supabase CLI.")
        ref = target.get("supabase_ref")
        if not ref:
            return fail("no_target", "No target Supabase project yet — run Provision first.")
        try:
            creds = json.loads(decrypt_secret(mig.target_secrets_enc) or "{}") if mig.target_secrets_enc else {}
        except Exception:
            creds = {}
        mgmt = creds.get("supabase_mgmt_token")
        db_pass = creds.get("db_pass")
        if not mgmt or not db_pass:
            return fail("no_creds",
                        "Missing the Supabase Management token / generated DB password — set target "
                        "credentials and run Provision first.")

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

        fx = creds.get("function_secrets") or {}
        commands = [
            "npm install -g supabase >/dev/null 2>&1 && supabase --version",
            f'supabase link --project-ref {ref} --password "$SUPABASE_DB_PASSWORD"',
            'supabase db push --password "$SUPABASE_DB_PASSWORD"',
        ]
        if (det.get("services") or {}).get("edge_functions"):
            if fx:
                # Set edge-function secrets before deploy. Values ride in env (below) and are
                # referenced as $NAME so they never appear in the command string / logs.
                commands.append("supabase secrets set "
                                + " ".join(f'{n}="${n}"' for n in fx)
                                + f" --project-ref {ref}")
            commands.append("supabase functions deploy")

        env = {"SUPABASE_ACCESS_TOKEN": mgmt, "SUPABASE_DB_PASSWORD": db_pass,
               **{k: str(v) for k, v in fx.items()}}
        emit(f"Cloning {owner}/{name} in a VM and applying schema to Supabase {ref}…\n")
        res = freestyle_client.run_commands(
            repo_url=repo_url,
            commands=commands,
            env=env,
            git_token=git_token,
        )
        if res is None:
            return fail("vm_error", "Couldn't reach the VM service to run the Transfer commands.")

        for cr in res.get("results", []):
            emit(f"$ {cr.get('command')}  [exit {cr.get('exitCode')}]\n")
            tail = (cr.get("stderr") or cr.get("stdout") or "")[-600:]
            if tail:
                emit(tail + "\n")

        if not res.get("ok"):
            failing = next((c for c in res.get("results", []) if c.get("exitCode")), None)
            step = failing.get("command") if failing else "a step"
            detail = (failing.get("stderr") or failing.get("stdout") or "")[-500:] if failing else ""
            msg = (f"Transfer failed at `{step}`. {detail}\n"
                   "(If this is a Lovable Cloud repo whose migrations lack the base schema, the "
                   "types.ts schema reconstruction — a follow-up — is needed.)")
            return fail("transfer_failed", msg)

        return done(f"Applied schema to Supabase {ref} via `supabase db push` (schema-only; "
                    f"data + auth.users are a follow-up).", artifacts={"supabase_ref": ref, "commands": commands})


register = run_engine.register(MigrationTransferEngine())
