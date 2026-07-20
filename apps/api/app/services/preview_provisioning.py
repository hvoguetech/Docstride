"""Preview provisioning (atlas #259) — the interactive full-stack route: Neon branch + Freestyle env.

Ties the two together: a durable per-spec Neon branch (data) + a persistent Freestyle env (the
running app, with the Neon ``DATABASE_URL`` injected) → a live preview URL. Additive + parallel to
the E2B autonomous route; **disabled unless both Neon and Freestyle are configured** (then the
``preview`` engine reports "not configured" and nothing else changes).

``PreviewEngine`` puts this on the RunEngine port so it's launched/observed like any other run —
the run's ``outcome``/``detail`` carry the preview URL + the handles needed to tear it down.
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun
from . import run_engine

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    from . import freestyle_client, neon_client
    return neon_client.is_enabled() and freestyle_client.is_enabled()


def provision_preview(db: Session, repository, *, spec_name: str,
                      run_id: Optional[str] = None, brief: Optional[str] = None,
                      run_recipe: Optional[dict] = None, git_token: Optional[str] = None,
                      extra_env: Optional[dict] = None) -> dict:
    """Provision a per-spec Neon branch + a Freestyle preview env wired to it, building from
    ``brief`` (the spec/prompt). Returns ``{enabled, preview_url?, neon_branch_id?,
    freestyle_env_id?, reason?}``. Best-effort — a failure at either step is reported, not raised."""
    from . import freestyle_client, neon_client

    if not is_enabled():
        return {"enabled": False,
                "reason": "preview route not configured (API: NEON_API_KEY + NEON_PROJECT_ID + "
                          "FREESTYLE_SERVICE_URL; freestyle-svc: FREESTYLE_API_KEY)"}

    branch = neon_client.provision_branch(f"spec-{spec_name}"[:63])
    if not branch or not branch.get("connection_uri"):
        return {"enabled": True, "reason": "could not provision a Neon branch"}

    repo_url = getattr(repository, "github_url", None)
    if not repo_url:
        neon_client.delete_branch(branch["branch_id"])  # don't leak the branch
        return {"enabled": True, "reason": "repository has no github_url to build a preview from"}

    env_vars = dict(extra_env or {})                          # user-supplied secrets (#302 P2)
    env_vars["DATABASE_URL"] = branch["connection_uri"]       # provisioned Neon DB wins
    env = freestyle_client.create_preview(
        repo_url=repo_url, env=env_vars, brief=brief, run_id=run_id,
        project_type=getattr(repository, "project_type", None), run_recipe=run_recipe,
        git_token=git_token,
    )
    if not env or not env.get("preview_url"):
        neon_client.delete_branch(branch["branch_id"])  # roll back the branch on env failure
        return {"enabled": True, "reason": "could not create a Freestyle preview env"}

    return {
        "enabled": True,
        "preview_url": env["preview_url"],
        "neon_branch_id": branch["branch_id"],
        "freestyle_env_id": env["env_id"],
    }


def teardown_preview(handle: dict) -> None:
    """Tear down a preview: destroy the Freestyle env + delete the Neon branch (best-effort)."""
    from . import freestyle_client, neon_client
    if handle.get("freestyle_env_id"):
        freestyle_client.teardown(handle["freestyle_env_id"])
    if handle.get("neon_branch_id"):
        neon_client.delete_branch(handle["neon_branch_id"])


class PreviewEngine(run_engine.RunEngine):
    runtime = "preview"

    def execute(self, db: Session, run: AgentRun) -> run_engine.RunOutcome:
        from ..models.document import Document, DocumentRevision
        from ..models.repository import Repository
        params = run.engine_input or {}
        repository = db.query(Repository).filter(Repository.id == run.repository_id).first()
        if repository is None:
            return run_engine.RunOutcome(status="failed", outcome="preview run has no repository")

        # Spec-as-build-brief: hand the Freestyle agent the spec Document's content to build from.
        brief, spec_name = params.get("prompt"), params.get("spec_name")
        doc_id = params.get("document_id")
        if doc_id:
            doc = db.query(Document).filter(Document.id == doc_id).first()
            if doc is not None:
                rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
                brief = (rev.content_text if rev else "") or brief
                spec_name = spec_name or doc.title

        result = provision_preview(db, repository,
                                   spec_name=spec_name or str(run.id),
                                   run_id=str(run.id), brief=brief)
        if not result.get("preview_url"):
            return run_engine.RunOutcome(status="failed",
                                         outcome=result.get("reason") or "preview provisioning failed",
                                         detail=result)
        # Persist the handle onto the run so promote/teardown/sync can find it later
        # (RunOutcome.detail isn't stored; engine_input is).
        run.engine_input = {**(run.engine_input or {}),
                            "freestyle_env_id": result.get("freestyle_env_id"),
                            "neon_branch_id": result.get("neon_branch_id"),
                            "preview_url": result.get("preview_url")}
        return run_engine.RunOutcome(status="completed",
                                     outcome=f"Preview live at {result['preview_url']}",
                                     detail=result)


def launch_preview(db: Session, *, repository, spec_name: str, document_id=None, prompt=None,
                   agent_user_id=None) -> AgentRun:
    """Open a ``preview`` run (provision Neon + Freestyle, building from the spec/prompt) and
    dispatch it through the port. ``document_id`` = the spec the agent builds from (living spec)."""
    from . import agent_dispatcher
    run = AgentRun(agent_user_id=agent_user_id, agent_name="preview",
                   repository_id=repository.id, workspace_id=repository.workspace_id,
                   runtime="preview",
                   engine_input={"spec_name": spec_name,
                                 "document_id": str(document_id) if document_id else None,
                                 "prompt": prompt},
                   status="running")
    db.add(run)
    db.commit()
    db.refresh(run)
    agent_dispatcher.get_dispatcher().dispatch(str(run.id))
    return run


register = run_engine.register(PreviewEngine())
