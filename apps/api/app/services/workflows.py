"""Workflow (methodology profile) registry (atlas #386 / #387).

A Workflow bundles a methodology's lifecycle phases (the rail), its template set, and terminology.
Phases reference RULE keys in `lifecycle.RULES` — the shared, stable rule library — so the rules
are reused across methodologies and only the labels / subset / order differ. This is the "flexible
external" layer over the invariant internals (SpecSections, FR/NFR + AC contract, gates).

Built-ins here are the code default; a DB-backed custom-workflow layer (scope-resolved, like
document_template) is a follow-up (#390), and the persisted per-scope ACTIVE selection is #388.
"""

from __future__ import annotations

from typing import Optional


def _p(key: str, label: str, rule: str) -> dict:
    return {"key": key, "label": label, "rule": rule}


# Built-in methodology profiles. `rule` values MUST exist in lifecycle.RULES.
WORKFLOWS: dict[str, dict] = {
    "gstack": {
        "slug": "gstack", "name": "gstack", "methodology": "gstack",
        "description": "Design-first. Long-form design docs with acceptance criteria baked in.",
        "phases": [
            _p("think", "Think", "spec_linked"),
            _p("plan", "Plan", "acs_defined"),
            _p("build", "Build", "run_executed"),
            _p("review", "Review", "review"),
            _p("test", "Test", "acs_met"),
            _p("ship", "Ship", "shipped"),
            _p("reflect", "Reflect", "reflect"),
        ],
        "templates": {"spec": "gstack-plan", "design": "design-doc"},
        "spec_pipeline": "interleaved-verified",  # FR+AC interleave + global AC critic (#428)
        "skill": "gstack-ros-adapter",
    },
    "spec-kit": {
        "slug": "spec-kit", "name": "Spec Kit", "methodology": "spec-kit",
        "description": "Spec Kit format. Separate spec, plan, and tasks documents.",
        "phases": [
            _p("specify", "Specify", "spec_linked"),
            _p("plan", "Plan", "acs_defined"),
            _p("tasks", "Tasks", "acs_defined"),
            _p("implement", "Implement", "run_executed"),
            _p("verify", "Verify", "acs_met"),
            _p("ship", "Ship", "shipped"),
        ],
        "templates": {"spec": "spec-kit-spec", "plan": "spec-kit-plan", "tasks": "spec-kit-tasks"},
        "spec_pipeline": "atlas-default",  # #428 re-points to speckit-split
        "skill": None,
    },
    "kiro": {
        "slug": "kiro", "name": "Kiro", "methodology": "kiro",
        "description": "Spec-first. Short requirement specs, one behaviour per document.",
        "phases": [
            _p("requirements", "Requirements", "spec_linked"),
            _p("design", "Design", "acs_defined"),
            _p("tasks", "Tasks", "run_executed"),
            _p("execute", "Execute", "acs_met"),
            _p("ship", "Ship", "shipped"),
        ],
        "templates": {"spec": "ears-prd", "design": "design-doc"},
        "spec_pipeline": "atlas-default",
        "skill": None,
    },
    "atlas-native": {
        "slug": "atlas-native", "name": "Atlas (native)", "methodology": "native",
        "description": "Ramanaos native. Minimal sections, strongest agent retrieval.",
        "phases": [
            _p("spec", "Spec", "spec_linked"),
            _p("plan", "Plan", "acs_defined"),
            _p("build", "Build", "run_executed"),
            _p("verify", "Verify", "acs_met"),
            _p("ship", "Ship", "shipped"),
            _p("reflect", "Reflect", "reflect"),
        ],
        "templates": {"spec": "product-spec", "design": "design-doc", "backend": "backend-dev"},
        "spec_pipeline": "atlas-default",
        "skill": None,
    },
}

DEFAULT_WORKFLOW = "gstack"


def get_workflow(slug: Optional[str]) -> dict:
    """The workflow for ``slug`` (built-in), or the platform default (gstack) if unknown/empty."""
    return WORKFLOWS.get((slug or "").strip(), WORKFLOWS[DEFAULT_WORKFLOW])


def available() -> list[dict]:
    """``[{slug, name}]`` for the workflow picker."""
    return [{"slug": w["slug"], "name": w["name"]} for w in WORKFLOWS.values()]


def workflows_full() -> list[dict]:
    """``[{slug, name, description, templates}]`` — lets the UI map a template category → the
    methodologies whose template set includes it (Document Templates grouping), and show each
    set's one-line description (Types "Change set" picker)."""
    return [{"slug": w["slug"], "name": w["name"], "description": w.get("description", ""),
             "templates": w.get("templates", {})}
            for w in WORKFLOWS.values()]


def resolve_active_slug(db=None, repository=None, workspace=None) -> tuple[str, str]:
    """``(slug, resolved_from)`` — the active workflow slug, precedence repo → workspace → platform
    default (gstack). ``resolved_from`` ∈ repo | workspace | default. Guarded: if the
    ``workflow_settings`` table doesn't exist yet (pre-migration) it falls back to the default."""
    if db is not None:
        try:
            from ..models.workflow_setting import WorkflowSetting
            if repository is not None:
                row = (db.query(WorkflowSetting)
                       .filter(WorkflowSetting.scope == "repo",
                               WorkflowSetting.repository_id == repository.id).first())
                if row and row.workflow_slug in WORKFLOWS:
                    return row.workflow_slug, "repo"
            ws_id = workspace.id if workspace is not None else getattr(repository, "workspace_id", None)
            if ws_id is not None:
                row = (db.query(WorkflowSetting)
                       .filter(WorkflowSetting.scope == "workspace",
                               WorkflowSetting.workspace_id == ws_id).first())
                if row and row.workflow_slug in WORKFLOWS:
                    return row.workflow_slug, "workspace"
        except Exception:  # table absent (pre-migration) / lookup failed → default
            try:
                db.rollback()
            except Exception:
                pass
    return DEFAULT_WORKFLOW, "default"


def resolve_active_workflow(db=None, repository=None, workspace=None) -> dict:
    """The ACTIVE workflow dict for a scope (repo → workspace → platform default gstack)."""
    slug, _ = resolve_active_slug(db, repository=repository, workspace=workspace)
    return get_workflow(slug)


def resolve_active_pipeline(db=None, repository=None, workspace=None) -> dict:
    """The active SPEC PIPELINE for a scope — the ``spec_pipeline`` of the active workflow
    (repo → workspace → platform default), guarded-fallback to ``atlas-default`` for an unknown or
    empty slug.

    The pipeline is a PROPERTY OF THE WORKFLOW (decided in #424), so this reuses the very same
    repo→workspace→platform ``WorkflowSetting`` chain as ``resolve_active_workflow`` — no separate
    setting or migration. Built-ins all point at ``atlas-default`` today; #428 introduces the
    alternative pipelines (interleaved-verified / speckit-split) and re-points gstack / spec-kit.
    """
    from .spec_pipeline.definitions import get_pipeline, stages_from_graph
    # A workspace's ACTIVE custom pipeline graph (#436) overrides the workflow's built-in.
    if db is not None:
        ws_id = getattr(workspace, "id", None) or getattr(repository, "workspace_id", None)
        if ws_id is not None:
            try:
                from ..models.spec_pipeline_graph import SpecPipelineGraph
                row = (db.query(SpecPipelineGraph)
                       .filter(SpecPipelineGraph.workspace_id == ws_id,
                               SpecPipelineGraph.is_active.is_(True)).first())
                if row is not None:
                    stages = stages_from_graph(row.graph or {})
                    if stages:
                        return {"slug": f"custom:{row.id}", "name": row.name, "stages": stages}
            except Exception:  # table absent (pre-migration) / lookup failed → fall back to built-in
                try:
                    db.rollback()
                except Exception:
                    pass
    wf = resolve_active_workflow(db, repository=repository, workspace=workspace)
    return get_pipeline(wf.get("spec_pipeline"))


def set_active_workflow(db, slug: str, *, repository=None, workspace=None,
                        created_by_id=None) -> dict:
    """Upsert the active workflow at repo scope (if ``repository``) or workspace scope. Commits.
    Returns the workflow dict. Raises ValueError on an unknown slug / missing scope."""
    from ..models.workflow_setting import WorkflowSetting
    if slug not in WORKFLOWS:
        raise ValueError(f"unknown workflow {slug!r}")
    if repository is not None:
        scope, ws_id, repo_id = "repo", None, repository.id
        q = db.query(WorkflowSetting).filter(WorkflowSetting.scope == "repo",
                                             WorkflowSetting.repository_id == repo_id)
    elif workspace is not None:
        scope, ws_id, repo_id = "workspace", workspace.id, None
        q = db.query(WorkflowSetting).filter(WorkflowSetting.scope == "workspace",
                                             WorkflowSetting.workspace_id == ws_id)
    else:
        raise ValueError("set_active_workflow needs a repository or workspace")
    row = q.first()
    if row is not None:
        row.workflow_slug = slug
    else:
        db.add(WorkflowSetting(scope=scope, workspace_id=ws_id, repository_id=repo_id,
                               workflow_slug=slug, created_by_id=created_by_id))
    db.commit()
    return get_workflow(slug)
