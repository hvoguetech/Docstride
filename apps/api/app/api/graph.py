"""Graph query surface (atlas #625, epic #607) — repo-scoped read API over the graph-svc substrate.

Thin, read-only proxy: resolve owner/repo → the tenant namespace (ws_<workspace_id>) and forward to the
Atlas-owned graph-svc (impact / coverage / hotspots / stats), keeping the service-to-service internal
token server-side. This is the surface the #613 Impact panel and the MCP graph tools sit on:

  impact    "if we remove X, what's affected?" — downstream blast radius from a node, grouped by type.
  coverage  structural accountability gaps (ACs without tests, sections without ACs, issues without PRs…).
  hotspots  the most load-bearing nodes (betweenness centrality).
  freshness how current this workspace's graph is vs. the SLO (a stale graph must not be trusted).

Requires GRAPH_SVC_URL. Per-tenant + access-gated (same repo access as every other endpoint); agents may
call it via their API key. The graph is a DERIVED read-model over Postgres — never a source of truth.
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..core.access import ensure_repo_access
from ..core.config import settings
from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.repository import Repository
from ..models.user import User
from ..services import semantica_ingest

logger = logging.getLogger(__name__)

router = APIRouter()


def _repo(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    repository = db.query(Repository).join(User, Repository.owner_id == User.id) \
        .filter(User.username == owner, Repository.name == repo).first()
    if not repository:
        raise HTTPException(status_code=404, detail="Repository not found")
    ensure_repo_access(repository, current_user, db)
    return repository


def _require_graph() -> None:
    if not settings.GRAPH_SVC_URL:
        raise HTTPException(status_code=503, detail="graph substrate not configured (GRAPH_SVC_URL unset)")


def _ns(repository: Repository) -> str:
    return f"ws_{repository.workspace_id}"


def _require_human(user: User) -> None:
    """Accountability gate (F13): only a human may reassign/retire work. Un-merging a confirmed dedup is
    such an action (it re-splits a term a person vouched for), so agents are refused."""
    if getattr(user, "user_type", "human") == "agent":
        raise HTTPException(status_code=403, detail="human-only action")


def _call(path: str, params: dict) -> dict:
    try:
        return semantica_ingest.graph_get(path, params)
    except Exception as exc:  # network / graph-svc error → 502 with the reason
        raise HTTPException(status_code=502, detail=f"graph-svc error: {exc}")


def _call_post(path: str, payload: dict) -> dict:
    try:
        return semantica_ingest.graph_post(path, payload)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"graph-svc error: {exc}")


# ── KG quality policy (atlas #638) ────────────────────────────────────────────────────────────────────
# The dedup/conflict detection knobs live as a resolved workspace/repo policy; these helpers turn a
# resolved policy dict into the graph-svc query/body knobs so every scan honours the configured thresholds.

def _dedup_query(policy: dict) -> dict:
    return {
        "confidence_floor": policy["dedup_confidence_floor"],
        "jaccard": policy["dedup_jaccard"],
        "acronym": policy["dedup_acronym_blocking"],
        "containment": policy["dedup_containment_blocking"],
        "band_high": policy["band_high"],
    }


def _conflict_body(policy: dict) -> dict:
    return {"confidence_floor": policy["conflict_confidence_floor"], "band_high": policy["band_high"]}


def _resolve_policy(db: Session, workspace=None, repository: Repository = None) -> dict:
    from ..models.graph_quality_config import resolve_graph_quality_policy
    return resolve_graph_quality_policy(db, workspace=workspace, repository=repository)


def _require_ws_owner(workspace, user: User) -> None:
    """Editing the KG quality policy is a governance act — workspace owner (or a platform superadmin) only.
    Reading the policy stays open to any workspace member (the scans they trigger already gate on access)."""
    if getattr(user, "is_superadmin", False):
        return
    if getattr(workspace, "owner_id", None) != user.id:
        raise HTTPException(status_code=403, detail="Workspace owner only")


@router.get("/impact")
async def impact(
    owner: str, repo: str,
    node_id: str = "", document_id: str = "", section_id: str = "", issue_number: int = 0,
    max_depth: int = Query(6, ge=1, le=10),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Downstream blast radius from ONE node ("if we remove X, what's affected?"). Identify the node by
    node_id (already namespaced) OR one of document_id / section_id / issue_number (resolved to the
    tenant node id). Impact traverses parent→child edges (spec→section→AC→test, MENTIONS, RESTS_ON)."""
    repository = _repo(owner, repo, db, current_user)
    _require_graph()
    ns = _ns(repository)
    nid = node_id
    if not nid and document_id:
        nid = f"{ns}:{document_id}"
    if not nid and section_id:
        nid = f"{ns}:{section_id}"
    if not nid and issue_number:
        iid = db.execute(text("select id from issues where repository_id = :r and number = :n"),
                         {"r": str(repository.id), "n": issue_number}).scalar()
        if not iid:
            raise HTTPException(status_code=404, detail=f"issue #{issue_number} not found")
        nid = f"{ns}:{iid}"
    if not nid:
        raise HTTPException(status_code=422,
                            detail="provide node_id, document_id, section_id, or issue_number")
    return _call("/impact", {"namespace": ns, "node_id": nid, "max_depth": max_depth})


@router.get("/coverage")
async def coverage(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Structural accountability gaps for this workspace's graph (ACs without a test, sections without an
    AC, issues without a PR, decisions without a run)."""
    repository = _repo(owner, repo, db, current_user)
    _require_graph()
    return _call("/coverage", {"namespace": _ns(repository)})


@router.get("/hotspots")
async def hotspots(
    owner: str, repo: str,
    top_n: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The most load-bearing nodes by betweenness centrality — where a change ripples widest."""
    repository = _repo(owner, repo, db, current_user)
    _require_graph()
    return _call("/hotspots", {"namespace": _ns(repository), "top_n": top_n})


@router.get("/stats")
async def stats(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Node/edge counts for this workspace's tenant graph."""
    repository = _repo(owner, repo, db, current_user)
    _require_graph()
    return _call("/stats", {"namespace": _ns(repository)})


def _store_scan(db: Session, workspace_id, kind: str, result, params, user_id) -> None:
    """Best-effort upsert of the LAST dedup/conflicts scan for a workspace (keep only the latest run).
    A storage failure must never break the scan response, so it swallows + rolls back on error."""
    if not workspace_id:
        return
    try:
        from ..models.graph_scan import GraphScan
        from sqlalchemy import func as _func
        row = (db.query(GraphScan)
               .filter(GraphScan.workspace_id == workspace_id, GraphScan.kind == kind).first())
        if row is None:
            row = GraphScan(workspace_id=workspace_id, kind=kind)
            db.add(row)
        row.result = result
        row.params = params
        row.ran_by = user_id
        row.ran_at = _func.now()
        db.commit()
    except Exception:  # pragma: no cover - persistence is best-effort
        db.rollback()


def _last_scan(db: Session, workspace_id, kind: str) -> dict:
    """The stored last run for (workspace, kind): {ran_at, ran_by_username, params, result} — nulls if
    it's never been run. Pure Postgres, no graph-svc call, so it's instant."""
    from ..models.graph_scan import GraphScan
    row = (db.query(GraphScan)
           .filter(GraphScan.workspace_id == workspace_id, GraphScan.kind == kind).first()
           if workspace_id else None)
    if row is None:
        return {"ran_at": None, "ran_by_username": None, "params": None, "result": None}
    uname = None
    if row.ran_by:
        u = db.query(User).filter(User.id == row.ran_by).first()
        uname = u.username if u else None
    return {"ran_at": row.ran_at.isoformat() if row.ran_at else None,
            "ran_by_username": uname, "params": row.params, "result": row.result}


@router.get("/dedup")
async def dedup(
    owner: str, repo: str,
    min_docs: int | None = Query(None, ge=1, le=20),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Suggested near-duplicate glossary merges (atlas #636 / #629) — same concept, different surface form
    (e.g. OMS ↔ Order Management System), with a canonical label, confidence, and shared-doc evidence.
    Detection only: nothing is merged; these are suggestions for human confirmation. Honours the resolved
    KG-quality policy (atlas #638; repo override → workspace). Stored as the last dedup scan (GET
    .../dedup/last) so the panel can show it without recomputing."""
    repository = _repo(owner, repo, db, current_user)
    _require_graph()
    policy = _resolve_policy(db, repository=repository)
    md = min_docs if min_docs is not None else policy["min_docs"]
    params = {"namespace": _ns(repository), "min_docs": md, "limit": limit, **_dedup_query(policy)}
    result = _call("/dedup/suggest", params)
    _store_scan(db, repository.workspace_id, "dedup", result, {"min_docs": md, "limit": limit},
                current_user.id)
    return result


@router.get("/dedup/last")
async def dedup_last(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The stored last dedup scan for this workspace (no recompute) — {ran_at, ran_by_username, params,
    result}, or nulls if it's never been scanned."""
    repository = _repo(owner, repo, db, current_user)
    return _last_scan(db, repository.workspace_id, "dedup")


def _resolve_shared_docs(db: Session, namespace: str, a: str, b: str, limit: int = 50) -> list[dict]:
    """The docs mentioning BOTH dedup terms, resolved to real Atlas documents (atlas #684). Calls
    graph-svc for the doc NODE ids, strips the ``<namespace>:`` prefix to the document UUID, and joins
    titles from Postgres. Best-effort: unresolvable/foreign nodes are dropped."""
    from ..models.document import Document
    res = _call("/dedup/shared-docs", {"namespace": namespace, "a": a, "b": b, "limit": limit})
    prefix = f"{namespace}:"
    ids: list[str] = []
    for d in (res.get("docs") or []):
        nid = d.get("id") or ""
        ids.append(nid[len(prefix):] if nid.startswith(prefix) else nid)
    if not ids:
        return []
    import uuid as _uuid
    valid = []
    for i in ids:
        try:
            valid.append(_uuid.UUID(i))
        except (ValueError, TypeError):
            continue
    if not valid:
        return []
    rows = db.query(Document.id, Document.title).filter(Document.id.in_(valid)).all()
    return [{"document_id": str(r[0]), "title": r[1]} for r in rows]


def _doc_titles_for(db: Session, namespace: str, namespaced_ids: list[str]) -> dict:
    """Resolve namespaced doc node ids (``<ns>:<uuid>``) → {namespaced_id: (document_id, title)} via
    Postgres, for linking source docs (atlas #685). Best-effort — unresolvable ids are omitted."""
    import uuid as _uuid
    from ..models.document import Document
    prefix = f"{namespace}:"
    by_uuid: dict = {}
    for nid in namespaced_ids:
        raw = nid[len(prefix):] if nid.startswith(prefix) else nid
        try:
            by_uuid[_uuid.UUID(raw)] = nid
        except (ValueError, TypeError):
            continue
    if not by_uuid:
        return {}
    rows = db.query(Document.id, Document.title).filter(Document.id.in_(list(by_uuid.keys()))).all()
    return {by_uuid[r[0]]: (str(r[0]), r[1]) for r in rows}


def _enrich_conflict_docs(db: Session, namespace: str, result: dict) -> dict:
    """Stamp each conflict definition's ``doc`` (a namespaced node id) with ``document_id`` + ``doc_title``
    so the panel can link to the source doc (atlas #685). Mutates + returns ``result``."""
    if not isinstance(result, dict):
        return result
    conflicts = result.get("conflicts") or []
    ids = {d.get("doc") for c in conflicts for d in (c.get("definitions") or []) if d.get("doc")}
    titles = _doc_titles_for(db, namespace, list(ids)) if ids else {}
    for c in conflicts:
        for d in (c.get("definitions") or []):
            hit = titles.get(d.get("doc"))
            if hit:
                d["document_id"], d["doc_title"] = hit
    return result


@router.get("/dedup/shared-docs")
async def dedup_shared_docs(
    owner: str, repo: str, a: str, b: str, limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The documents that mention BOTH terms of a dedup pair — the evidence behind the merge (atlas
    #684). ``a``/``b`` are the two term node ids from the suggestion."""
    repository = _repo(owner, repo, db, current_user)
    _require_graph()
    return {"docs": _resolve_shared_docs(db, _ns(repository), a, b, limit=limit)}


def _resolve_term_docs(db: Session, namespace: str, term_id: str, limit: int = 200) -> list[dict]:
    """The docs mentioning a single term, resolved to real Atlas documents (atlas #693). Same shape as
    _resolve_shared_docs: strips the ``<namespace>:`` prefix off doc node ids → document titles."""
    from ..models.document import Document
    import uuid as _uuid
    res = _call("/term-docs", {"namespace": namespace, "term_id": term_id, "limit": limit})
    prefix = f"{namespace}:"
    valid = []
    for d in (res.get("docs") or []):
        nid = d.get("id") or ""
        raw = nid[len(prefix):] if nid.startswith(prefix) else nid
        try:
            valid.append(_uuid.UUID(raw))
        except (ValueError, TypeError):
            continue
    if not valid:
        return []
    rows = db.query(Document.id, Document.title).filter(Document.id.in_(valid)).all()
    return [{"document_id": str(r[0]), "title": r[1]} for r in rows]


@router.get("/terms/mention-docs")
async def term_mention_docs(
    owner: str, repo: str, term_id: str, limit: int = 200,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The documents a glossary term appears in — so the All-terms list can show which docs (atlas #693)."""
    repository = _repo(owner, repo, db, current_user)
    _require_graph()
    return {"docs": _resolve_term_docs(db, _ns(repository), term_id, limit=limit)}


class DedupMergeBody(BaseModel):
    from_id: str
    into_id: str
    canonical: str
    from_label: str = ""
    into_label: str = ""


@router.post("/dedup/merge", status_code=201)
async def dedup_merge(
    owner: str, repo: str, body: DedupMergeBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """PROPOSE folding one glossary term into another (atlas #637) — takes a pair from ``/dedup`` and files
    a human-gated ``dedup_merge`` proposal. Agents MAY propose; a HUMAN approves it via
    ``POST /proposals/{id}/decide``, which persists the alias (so the merge survives the 6h reconcile) and
    merges the live graph. Nothing is merged on this call — it only creates the pending proposal."""
    repository = _repo(owner, repo, db, current_user)
    if repository.workspace_id is None:
        raise HTTPException(status_code=422, detail="repository has no workspace (dedup is workspace-scoped)")
    if not body.from_id or not body.into_id or body.from_id == body.into_id:
        raise HTTPException(status_code=422, detail="from_id/into_id must be distinct and non-empty")
    from ..models.proposal import Proposal
    prop = Proposal(
        repository_id=repository.id, workspace_id=repository.workspace_id,
        kind="dedup_merge", status="pending", proposed_by=current_user.id,
        rationale=f"Merge '{body.from_label or body.from_id}' → '{body.canonical}'",
        payload={"namespace": _ns(repository), "from_id": body.from_id, "into_id": body.into_id,
                 "canonical": body.canonical, "from_label": body.from_label, "into_label": body.into_label},
    )
    db.add(prop)
    db.commit()
    db.refresh(prop)
    return {"proposal_id": str(prop.id), "status": prop.status, "kind": prop.kind}


@router.get("/aliases")
async def aliases(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Confirmed glossary merges applied to this workspace's graph (atlas #637) — the aliases re-applied on
    every reindex so a human-approved merge survives the 6h reconcile."""
    repository = _repo(owner, repo, db, current_user)
    from ..models.term_alias import TermAlias
    rows = (db.query(TermAlias)
            .filter(TermAlias.workspace_id == repository.workspace_id)
            .order_by(TermAlias.created_at.desc()).all())
    return {"aliases": [{"alias_term_id": r.alias_term_id, "canonical_term_id": r.canonical_term_id,
                         "alias_label": r.alias_label, "canonical_label": r.canonical_label,
                         "reason": r.reason,
                         "created_at": r.created_at.isoformat() if r.created_at else None}
                        for r in rows],
            "count": len(rows)}


@router.delete("/aliases/{alias_term_id}")
async def unmerge(
    owner: str, repo: str, alias_term_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Undo a confirmed merge (atlas #637) — remove the alias so future reindexes stop folding the term.
    Human-only (un-merging reassigns accountability). The live graph re-splits on the next reconcile."""
    _require_human(current_user)
    repository = _repo(owner, repo, db, current_user)
    from ..models.term_alias import TermAlias
    row = (db.query(TermAlias)
           .filter(TermAlias.workspace_id == repository.workspace_id,
                   TermAlias.alias_term_id == alias_term_id).first())
    if row is None:
        raise HTTPException(status_code=404, detail="alias not found")
    db.delete(row)
    db.commit()
    return {"status": "removed", "alias_term_id": alias_term_id}


@router.get("/conflicts")
async def conflicts(
    owner: str, repo: str,
    min_docs: int | None = Query(None, ge=1, le=20),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Glossary terms defined DIVERGENTLY across this workspace's docs (atlas #639 / #629) — one term,
    contradictory meanings a human must reconcile, each with a confidence + band. Detection only. Honours
    the resolved KG-quality policy (atlas #638; repo override → workspace). graph-svc doesn't persist doc
    text, so we ship the workspace's current-revision doc texts with the request."""
    repository = _repo(owner, repo, db, current_user)
    _require_graph()
    policy = _resolve_policy(db, repository=repository)
    md = min_docs if min_docs is not None else policy["min_docs"]
    docs = semantica_ingest.extract_doc_texts(db, str(repository.workspace_id))
    resolved = semantica_ingest.workspace_resolution_ids(db, str(repository.workspace_id))
    result = _call_post("/conflict/suggest",
                        {"namespace": _ns(repository), "documents": docs, "min_docs": md,
                         "limit": limit, "resolved": resolved, **_conflict_body(policy)})
    result = _enrich_conflict_docs(db, _ns(repository), result)  # link source docs (atlas #685)
    _store_scan(db, repository.workspace_id, "conflicts", result, {"min_docs": md, "limit": limit},
                current_user.id)
    return result


@router.get("/conflicts/last")
async def conflicts_last(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The stored last conflicts scan for this workspace (no recompute) — {ran_at, ran_by_username,
    params, result}, or nulls if it's never been scanned."""
    repository = _repo(owner, repo, db, current_user)
    return _last_scan(db, repository.workspace_id, "conflicts")


class ConflictResolveBody(BaseModel):
    term_id: str
    label: str = ""
    canonical_definition: str


@router.post("/conflicts/resolve", status_code=201)
async def conflicts_resolve(
    owner: str, repo: str, body: ConflictResolveBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """PROPOSE resolving a divergent-definition conflict (atlas #641) — declare the authoritative definition
    for a term #639 flagged. Files a human-gated `conflict_resolution` proposal; a HUMAN approves it via
    `POST /proposals/{id}/decide`, which persists the resolution (detection then skips it) + records a
    Decision. Nothing changes on this call — it only creates the pending proposal."""
    repository = _repo(owner, repo, db, current_user)
    if repository.workspace_id is None:
        raise HTTPException(status_code=422, detail="repository has no workspace (glossary is workspace-scoped)")
    if not body.term_id or not body.canonical_definition.strip():
        raise HTTPException(status_code=422, detail="term_id and canonical_definition are required")
    from ..models.proposal import Proposal
    prop = Proposal(
        repository_id=repository.id, workspace_id=repository.workspace_id,
        kind="conflict_resolution", status="pending", proposed_by=current_user.id,
        rationale=f"Resolve '{body.label or body.term_id}': {body.canonical_definition[:200]}",
        payload={"namespace": _ns(repository), "term_id": body.term_id, "label": body.label,
                 "canonical_definition": body.canonical_definition},
    )
    db.add(prop)
    db.commit()
    db.refresh(prop)
    return {"proposal_id": str(prop.id), "status": prop.status, "kind": prop.kind}


@router.get("/conflicts/resolutions")
async def conflict_resolutions(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Resolved glossary conflicts for this workspace (atlas #641) — the authoritative definitions a human
    declared. Detection skips these terms."""
    repository = _repo(owner, repo, db, current_user)
    from ..models.term_resolution import TermResolution
    rows = (db.query(TermResolution)
            .filter(TermResolution.workspace_id == repository.workspace_id)
            .order_by(TermResolution.created_at.desc()).all())
    return {"resolutions": [{"term_id": r.term_id, "label": r.label,
                             "canonical_definition": r.canonical_definition, "reason": r.reason,
                             "created_at": r.created_at.isoformat() if r.created_at else None}
                            for r in rows],
            "count": len(rows)}


@router.delete("/conflicts/resolutions/{term_id}")
async def conflict_unresolve(
    owner: str, repo: str, term_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Undo a conflict resolution (atlas #641) — remove it so detection surfaces the term again. Human-only."""
    _require_human(current_user)
    repository = _repo(owner, repo, db, current_user)
    from ..models.term_resolution import TermResolution
    row = (db.query(TermResolution)
           .filter(TermResolution.workspace_id == repository.workspace_id,
                   TermResolution.term_id == term_id).first())
    if row is None:
        raise HTTPException(status_code=404, detail="resolution not found")
    db.delete(row)
    db.commit()
    return {"status": "removed", "term_id": term_id}


@router.get("/terms")
async def repo_terms(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Authored glossary definitions for this repo's workspace (atlas #642) — a read alias of the
    workspace endpoint so the repo-bound doc read view can resolve ``[[term]]`` chips by owner/repo
    (matching how it already resolves ``[[spec]]`` cross-links via /repos/{o}/{r}/documents)."""
    repository = _repo(owner, repo, db, current_user)
    from ..models.term_definition import TermDefinition
    rows = (db.query(TermDefinition)
            .filter(TermDefinition.workspace_id == repository.workspace_id)
            .order_by(TermDefinition.updated_at.desc()).all())
    return {"terms": [_term_row(d) for d in rows], "count": len(rows)}


@router.get("/freshness")
async def freshness(
    owner: str, repo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """How current this workspace's graph is vs. the freshness SLO (atlas #631) — a stale/never graph
    must not be trusted for decisions."""
    repository = _repo(owner, repo, db, current_user)
    from ..tasks.semantica_tasks import get_freshness
    return get_freshness(str(repository.workspace_id))


class AskBody(BaseModel):
    question: str


@router.post("/ask")
async def ask(
    owner: str, repo: str, body: AskBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Natural-language Q&A over the graph (atlas #633) — impact / provenance / coverage / hotspots
    routed from free text, answered by traversal (not NL→SQL). Grounded + tenant-scoped; fail-open."""
    repository = _repo(owner, repo, db, current_user)
    _require_graph()
    from ..services import ai_stage_resolver, graph_qa
    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
    return graph_qa.answer(db, body.question, repository, creds=creds)


# ── Workspace-addressable graph surface ──────────────────────────────────────
# The graph namespace IS the workspace (ws_<workspace_id>) — a repo only ever served to resolve that
# workspace. So repo-less workspace specs are first-class here: address the SAME substrate by slug, no
# repo (real or default) required (atlas — "a spec is a spec"). Mounted at /workspaces/{slug}/graph.
ws_router = APIRouter()


def _workspace(slug: str, db: Session, current_user: User):
    from .workspace_scoped import get_workspace_or_404
    return get_workspace_or_404(slug, db, current_user)


def _ns_ws(workspace) -> str:
    return f"ws_{workspace.id}"


@ws_router.get("/impact")
async def ws_impact(
    slug: str,
    node_id: str = "", document_id: str = "", section_id: str = "",
    max_depth: int = Query(6, ge=1, le=10),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Downstream blast radius for a workspace spec's node — identify it by node_id / document_id /
    section_id. Workspace-namespaced, so no repo needed (the repo-scoped twin's workspace-native form)."""
    workspace = _workspace(slug, db, current_user)
    _require_graph()
    ns = _ns_ws(workspace)
    nid = node_id or (f"{ns}:{document_id}" if document_id else (f"{ns}:{section_id}" if section_id else ""))
    if not nid:
        raise HTTPException(status_code=422, detail="provide node_id, document_id, or section_id")
    return _call("/impact", {"namespace": ns, "node_id": nid, "max_depth": max_depth})


@ws_router.get("/coverage")
async def ws_coverage(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Structural accountability gaps for this workspace's graph."""
    workspace = _workspace(slug, db, current_user)
    _require_graph()
    return _call("/coverage", {"namespace": _ns_ws(workspace)})


@ws_router.get("/hotspots")
async def ws_hotspots(
    slug: str,
    top_n: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The most load-bearing nodes by betweenness centrality for this workspace's graph."""
    workspace = _workspace(slug, db, current_user)
    _require_graph()
    return _call("/hotspots", {"namespace": _ns_ws(workspace), "top_n": top_n})


@ws_router.get("/stats")
async def ws_stats(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Node/edge counts for this workspace's tenant graph."""
    workspace = _workspace(slug, db, current_user)
    _require_graph()
    return _call("/stats", {"namespace": _ns_ws(workspace)})


@ws_router.get("/freshness")
async def ws_freshness(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """How current this workspace's graph is vs. the freshness SLO."""
    workspace = _workspace(slug, db, current_user)
    from ..tasks.semantica_tasks import get_freshness
    return get_freshness(str(workspace.id))


# ── Authored term definitions + [[term]] references (atlas #642, part of #629) ──
# The human-authored source of truth for a glossary term's meaning (the extracted graph has labels only),
# referenced inline from PRDs via [[Term]]. Workspace-scoped — docs may be repo-less and the glossary is
# per-workspace. term_id is derived from the label deterministically (same slug as graph-svc extraction).
class TermDefineBody(BaseModel):
    label: str
    definition: str
    term_id: str = ""


def _term_row(d) -> dict:
    return {"term_id": d.term_id, "label": d.label, "definition": d.definition, "status": d.status,
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None}


@ws_router.get("/terms")
async def ws_terms(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The workspace glossary's AUTHORED definitions (atlas #642) — most-recent first. Suppressed terms
    (atlas #664/#665, incl. soft-hidden whose definition is kept) are omitted."""
    workspace = _workspace(slug, db, current_user)
    from ..models.term_definition import TermDefinition
    from ..models.term_blocklist import TermBlocklist
    blocked = {b.term_id for b in db.query(TermBlocklist.term_id)
               .filter(TermBlocklist.workspace_id == workspace.id).all()}
    rows = (db.query(TermDefinition).filter(TermDefinition.workspace_id == workspace.id)
            .order_by(TermDefinition.updated_at.desc()).all())
    return {"terms": [_term_row(d) for d in rows if d.term_id not in blocked],
            "count": sum(1 for d in rows if d.term_id not in blocked)}


@ws_router.get("/terms/lookup")
async def ws_term_lookup(
    slug: str, label: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Resolve a ``[[label]]`` reference to its definition (atlas #642) — powers the inline term chip's
    hover. Case-insensitive on the label. ``found: false`` when the term has no authored definition yet."""
    workspace = _workspace(slug, db, current_user)
    from ..models.term_definition import TermDefinition
    from ..models.term_blocklist import TermBlocklist
    tid = semantica_ingest.term_id_for(str(workspace.id), label)
    # A suppressed term (atlas #664/#665) resolves as not-found — its [[chip]] must not show a hidden def.
    if (db.query(TermBlocklist.id)
            .filter(TermBlocklist.workspace_id == workspace.id, TermBlocklist.term_id == tid).first()):
        return {"found": False, "term_id": tid, "label": label}
    d = (db.query(TermDefinition)
         .filter(TermDefinition.workspace_id == workspace.id, TermDefinition.term_id == tid).first())
    if d is None:
        return {"found": False, "term_id": tid, "label": label}
    return {"found": True, **_term_row(d)}


@ws_router.get("/terms/backlinks")
async def ws_term_backlinks(
    slug: str, label: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Docs in this workspace that reference ``[[label]]`` (atlas #642) — the term's backlinks."""
    workspace = _workspace(slug, db, current_user)
    docs = semantica_ingest.term_backlinks(db, str(workspace.id), label)
    return {"label": label, "backlinks": docs, "count": len(docs)}


@ws_router.post("/terms/define", status_code=201)
async def ws_term_define(
    slug: str, body: TermDefineBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Author (or update) a glossary term's canonical definition (atlas #642). A human's authored
    definition is ``verified`` (top trust); an agent's is ``suggested`` until a human confirms it —
    accountability. Idempotent on (workspace, term_id); re-defining updates in place."""
    workspace = _workspace(slug, db, current_user)
    if not body.label.strip() or not body.definition.strip():
        raise HTTPException(status_code=422, detail="label and definition are required")
    from ..models.term_definition import TermDefinition
    tid = body.term_id or semantica_ingest.term_id_for(str(workspace.id), body.label)
    is_human = getattr(current_user, "user_type", "human") != "agent"
    status = "verified" if is_human else "suggested"
    d = (db.query(TermDefinition)
         .filter(TermDefinition.workspace_id == workspace.id, TermDefinition.term_id == tid).first())
    if d is None:
        d = TermDefinition(workspace_id=workspace.id, term_id=tid, label=body.label.strip()[:200],
                           definition=body.definition.strip(), status=status, authored_by=current_user.id)
        db.add(d)
    else:
        d.label = body.label.strip()[:200]
        d.definition = body.definition.strip()
        d.status = status
        d.authored_by = current_user.id
    db.commit()
    db.refresh(d)
    return _term_row(d)


@ws_router.delete("/terms/{term_id}")
async def ws_term_delete(
    slug: str, term_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Remove an authored definition (atlas #642) — human-only (deleting a vouched-for definition
    reassigns accountability)."""
    _require_human(current_user)
    workspace = _workspace(slug, db, current_user)
    from ..models.term_definition import TermDefinition
    d = (db.query(TermDefinition)
         .filter(TermDefinition.workspace_id == workspace.id, TermDefinition.term_id == term_id).first())
    if d is None:
        raise HTTPException(status_code=404, detail="term definition not found")
    db.delete(d)
    db.commit()
    return {"status": "removed", "term_id": term_id}


# ── Glossary term browse + durable removal (atlas #664, part of #629) ──
# The glossary is enriched from many sources (doc extraction, business-profile seeding, authored defs).
# These endpoints let a human SEE every term and REMOVE one for good: delete its definition + graph node
# AND blocklist it so re-ingesting its source docs won't bring it back. Human-only removal.
class TermRemoveBody(BaseModel):
    term_id: str
    label: str = ""
    reason: str = ""
    mode: str = "hard"   # 'soft' = hide but keep the definition; 'hard' = purge the definition too (#665)


@ws_router.get("/terms/all")
async def ws_terms_all(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Every glossary term — extracted (graph) ∪ authored (definitions), minus removed ones (atlas #664).
    ``status`` is verified|suggested for authored terms, else 'extracted'. Powers the Browse-all-terms list."""
    workspace = _workspace(slug, db, current_user)
    from ..models.term_definition import TermDefinition
    from ..models.term_blocklist import TermBlocklist
    defs = {d.term_id: d for d in db.query(TermDefinition)
            .filter(TermDefinition.workspace_id == workspace.id).all()}
    blocked = {b.term_id for b in db.query(TermBlocklist)
               .filter(TermBlocklist.workspace_id == workspace.id).all()}
    extracted: dict = {}
    if settings.GRAPH_SVC_URL:
        try:
            r = semantica_ingest.graph_get("/terms", {"namespace": _ns_ws(workspace), "limit": 2000})
            for t in r.get("terms", []):
                extracted[t["term_id"]] = t
        except Exception as exc:  # graph down → still show authored terms
            logger.warning("graph /terms failed for ws=%s: %s", workspace.id, exc)
    out, seen = [], set()
    for tid, t in extracted.items():
        if tid in blocked:
            continue
        d = defs.get(tid)
        out.append({"term_id": tid, "label": t.get("label", ""), "doc_count": t.get("doc_count", 0),
                    "status": d.status if d else "extracted", "has_definition": d is not None})
        seen.add(tid)
    for tid, d in defs.items():                   # authored terms not (yet) in the graph
        if tid in seen or tid in blocked:
            continue
        out.append({"term_id": tid, "label": d.label, "doc_count": 0,
                    "status": d.status, "has_definition": True})
    out.sort(key=lambda x: (-x["doc_count"], x["label"].lower()))
    return {"terms": out, "count": len(out)}


@ws_router.post("/terms/remove")
async def ws_term_remove(
    slug: str, body: TermRemoveBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Suppress a term from the glossary (atlas #664/#665) — human-only. ``mode='soft'`` HIDES the term but
    KEEPS its authored definition (restore brings it back); ``mode='hard'`` also DELETES the definition
    (purge). Both delete the live graph node and blocklist the term so re-ingesting its source docs won't
    re-extract it. Idempotent; re-removing as 'hard' upgrades a prior soft-hide (and deletes the def)."""
    _require_human(current_user)
    workspace = _workspace(slug, db, current_user)
    if not body.term_id.strip():
        raise HTTPException(status_code=422, detail="term_id required")
    mode = body.mode if body.mode in ("soft", "hard") else "hard"
    from ..models.term_definition import TermDefinition
    from ..models.term_blocklist import TermBlocklist
    label = (body.label or "").strip()
    d = (db.query(TermDefinition)
         .filter(TermDefinition.workspace_id == workspace.id, TermDefinition.term_id == body.term_id).first())
    if d is not None:
        label = label or d.label
        if mode == "hard":            # purge deletes the authored definition; soft keeps it (just hidden)
            db.delete(d)
    label = (label or body.term_id)[:200]
    if settings.GRAPH_SVC_URL:                    # instant removal from the live graph (best-effort)
        try:
            semantica_ingest.graph_delete_term(_ns_ws(workspace), body.term_id)
        except Exception as exc:
            logger.warning("graph term delete failed for ws=%s term=%s: %s", workspace.id, body.term_id, exc)
    exists = (db.query(TermBlocklist)
              .filter(TermBlocklist.workspace_id == workspace.id, TermBlocklist.term_id == body.term_id).first())
    if exists is None:                            # durable record (idempotent)
        db.add(TermBlocklist(workspace_id=workspace.id, term_id=body.term_id, label=label,
                             mode=mode, reason=(body.reason.strip() or None), blocked_by=current_user.id))
    else:
        exists.mode = mode                        # allow upgrading soft → hard (def already deleted above)
        if body.reason.strip():
            exists.reason = body.reason.strip()
    db.commit()
    return {"status": "removed", "term_id": body.term_id, "mode": mode}


@ws_router.get("/blocklist")
async def ws_blocklist(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Terms a human has REMOVED from this workspace's glossary (atlas #664) — the removed-terms list."""
    workspace = _workspace(slug, db, current_user)
    from ..models.term_blocklist import TermBlocklist
    rows = (db.query(TermBlocklist).filter(TermBlocklist.workspace_id == workspace.id)
            .order_by(TermBlocklist.created_at.desc()).all())
    return {"blocked": [{"term_id": r.term_id, "label": r.label, "mode": r.mode or "hard",
                         "reason": r.reason,
                         "created_at": r.created_at.isoformat() if r.created_at else None}
                        for r in rows], "count": len(rows)}


@ws_router.delete("/blocklist/{term_id}")
async def ws_unblock(
    slug: str, term_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Un-block a removed term (atlas #664) — human-only. It becomes eligible to be re-extracted from docs
    again; this does NOT re-add it immediately."""
    _require_human(current_user)
    workspace = _workspace(slug, db, current_user)
    from ..models.term_blocklist import TermBlocklist
    r = (db.query(TermBlocklist)
         .filter(TermBlocklist.workspace_id == workspace.id, TermBlocklist.term_id == term_id).first())
    if r is None:
        raise HTTPException(status_code=404, detail="term is not on the blocklist")
    db.delete(r)
    db.commit()
    return {"status": "unblocked", "term_id": term_id}


# ── Rich KG (beta) via the Semantica service — ADDITIVE alongside the native glossary (atlas) ──
# Typed entity + relation extraction (the term↔term relations the native graph lacks). Opt-in: 503 when
# SEMANTICA_SVC_URL is unset. Read-only + on-demand (does NOT persist or touch the graph-svc glossary).
# Default product/PRD ontology (atlas) — naming the types makes the LLM enumerate each category
# exhaustively (e.g. every state of an order) instead of only the salient relations. Overridable per call.
_DEFAULT_ENTITY_TYPES = ["Product", "Feature", "Component", "Service", "System", "Actor", "Persona",
                         "State", "Event", "Decision", "Metric", "Integration"]
_DEFAULT_RELATION_TYPES = ["has_state", "transitions_to", "triggered_by", "depends_on", "integrates_with",
                           "owned_by", "part_of", "triggers", "produces", "consumes", "related_to"]


class RichExtractBody(BaseModel):
    text: str = ""
    document_ids: list[str] = []
    limit: int = 5
    entity_types: Optional[list[str]] = None      # None → the default product ontology; [] → unguided
    relation_types: Optional[list[str]] = None


def _rich_flat(v) -> str:
    if isinstance(v, dict):
        return (v.get("text") or v.get("name") or v.get("entity") or v.get("value") or "").strip()
    return str(v).strip() if v is not None else ""


def _rich_aggregate(texts: list[str], ent_types, rel_types) -> tuple[list, list]:
    """Call the Semantica KG service for each text and aggregate/dedup into (entities, relations).
    Entities dedup by (text, label); relations by (source, predicate, target). Raises on service error."""
    ents: dict = {}
    rels: list = []
    seen_rel: set = set()
    for txt in texts:
        res = semantica_ingest.semantica_svc_extract(
            txt, entity_types=ent_types or None, relation_types=rel_types or None)
        for e in res.get("entities", []) or []:
            t = _rich_flat(e)
            lab = ((e.get("label") or e.get("type")) if isinstance(e, dict) else "") or ""
            if not t:
                continue
            ents.setdefault((t.lower(), lab.lower()), {
                "text": t, "label": lab or "UNKNOWN",
                "confidence": e.get("confidence") if isinstance(e, dict) else None})
        for r in res.get("relations", []) or []:
            if not isinstance(r, dict):
                continue
            s = _rich_flat(r.get("source") or r.get("subject"))
            o = _rich_flat(r.get("target") or r.get("object"))
            p = (r.get("relation") or r.get("type") or r.get("predicate") or "").strip()
            if not (s and o and p):
                continue
            k = (s.lower(), p.lower(), o.lower())
            if k in seen_rel:
                continue
            seen_rel.add(k)
            rels.append({"source": s, "relation": p, "target": o, "confidence": r.get("confidence")})
    return list(ents.values()), rels


def _folder_subtree_texts(db: Session, workspace, folder, *, cap: int = 6000, max_docs: int = 40) -> list[str]:
    """Current-revision markdown of every active document in ``folder`` and its descendants (LTREE subtree),
    truncated to ``cap`` chars, capped at ``max_docs`` — the source texts for a folder-level rich scan."""
    from ..models.document import Folder, Document, DocumentRevision, ContextStatus
    fids = [folder.id]
    if folder.path:
        rows = db.execute(text(
            "select id from folders where workspace_id = :ws and path <@ CAST(:p AS ltree)"),
            {"ws": str(workspace.id), "p": str(folder.path)}).fetchall()
        fids = [r[0] for r in rows] or fids
    q = (db.query(Document.title, DocumentRevision.content_text)
         .join(DocumentRevision, Document.current_revision_id == DocumentRevision.id)
         .filter(Document.workspace_id == workspace.id, Document.folder_id.in_(fids),
                 Document.context_status == ContextStatus.active)
         .limit(max_docs).all())
    return [(c or "")[:cap] for _title, c in q if (c or "").strip()]


@ws_router.post("/rich-extract")
async def ws_rich_extract(
    slug: str, body: RichExtractBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Rich KG (beta): typed entities + relations from the Semantica KG service, ADDITIVE alongside the
    native glossary. Extracts from ``text`` if given, else from up to ``limit`` of this workspace's docs.
    On-demand + read-only (nothing persisted). 503 when SEMANTICA_SVC_URL is unset."""
    workspace = _workspace(slug, db, current_user)
    if not settings.SEMANTICA_SVC_URL:
        raise HTTPException(status_code=503, detail="Semantica KG service not configured (SEMANTICA_SVC_URL unset)")

    sources: list[str] = []
    if body.text.strip():
        sources.append(body.text.strip()[:8000])
    else:
        docs = semantica_ingest.extract_doc_texts(db, str(workspace.id))
        if body.document_ids:
            wanted = set(body.document_ids)
            docs = [d for d in docs if d["id"] in wanted or str(d["id"]).split(":")[-1] in wanted]
        for d in docs[: max(1, min(body.limit, 20))]:
            t = (d.get("text") or "").strip()
            if t:
                sources.append(t[:6000])
    if not sources:
        return {"entities": [], "relations": [], "docs_scanned": 0}

    # Schema guidance: default to the product ontology for exhaustive recall; a caller may override
    # (or pass [] to go unguided). None → defaults; [] → no schema.
    ent_types = _DEFAULT_ENTITY_TYPES if body.entity_types is None else body.entity_types
    rel_types = _DEFAULT_RELATION_TYPES if body.relation_types is None else body.relation_types
    try:
        entities, relations = _rich_aggregate(sources, ent_types, rel_types)
    except Exception as exc:
        logger.warning("rich-extract failed for ws=%s: %s", workspace.id, exc)
        raise HTTPException(status_code=502, detail=f"Semantica KG service error: {exc}")
    return {"entities": entities, "relations": relations, "docs_scanned": len(sources)}


# ── Folder-level rich KG (atlas #669) — scan a folder's document subtree, PERSIST the graph so it stays
# shown until an explicit re-scan (one row per workspace+folder). Powers the visual graph view.
class RichScanBody(BaseModel):
    folder_id: str
    entity_types: Optional[list[str]] = None
    relation_types: Optional[list[str]] = None


def _rich_scan_payload(row, folder) -> dict:
    r = (row.result if row else None) or {"entities": [], "relations": []}
    return {
        "folder_id": str(folder.id), "folder_name": folder.name,
        "entities": r.get("entities", []), "relations": r.get("relations", []),
        "doc_count": row.doc_count if row else 0,
        "ran_at": row.ran_at.isoformat() if (row and row.ran_at) else None,
        "saved": row is not None,
    }


def _ws_folder(db, workspace, folder_id):
    from ..models.document import Folder
    folder = db.query(Folder).filter(Folder.id == folder_id, Folder.workspace_id == workspace.id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found in this workspace")
    return folder


def _rkg_ns(workspace) -> str:
    # Rich KG lives in its OWN per-workspace namespace, separate from the native ws_<id> graph (#671).
    return f"rkg_ws_{workspace.id}"


def _rkg_id(s: str) -> str:
    return (s or "").strip().lower()


def _push_rich_to_graph(workspace, folder, entities: list, relations: list) -> None:
    """Best-effort: persist the folder's rich KG into graph-svc so it's queryable/expandable (#671).
    Never fails the scan."""
    if not settings.GRAPH_SVC_URL:
        return
    try:
        nodes = [{"id": _rkg_id(e["text"]), "label": e["text"], "type": e.get("label") or "Entity"}
                 for e in entities if e.get("text")]
        edges = [{"source": _rkg_id(r["source"]), "target": _rkg_id(r["target"]), "type": r["relation"]}
                 for r in relations if r.get("source") and r.get("target")]
        semantica_ingest.rkg_replace(_rkg_ns(workspace), str(folder.id), nodes, edges)
    except Exception as exc:
        logger.warning("rkg push failed for ws=%s folder=%s: %s", workspace.id, folder.id, exc)


@ws_router.post("/rich-scan")
async def ws_rich_scan(
    slug: str, body: RichScanBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Scan a folder's document subtree into a rich KG (typed entities + relations) and SAVE it (atlas #669)
    — one stored scan per (workspace, folder), upserted on re-scan. 503 when SEMANTICA_SVC_URL is unset."""
    import datetime as _dt
    from ..models.rich_kg_scan import RichKgScan
    workspace = _workspace(slug, db, current_user)
    if not settings.SEMANTICA_SVC_URL:
        raise HTTPException(status_code=503, detail="Semantica KG service not configured (SEMANTICA_SVC_URL unset)")
    folder = _ws_folder(db, workspace, body.folder_id)
    texts = _folder_subtree_texts(db, workspace, folder)
    ent_types = _DEFAULT_ENTITY_TYPES if body.entity_types is None else body.entity_types
    rel_types = _DEFAULT_RELATION_TYPES if body.relation_types is None else body.relation_types
    try:
        entities, relations = _rich_aggregate(texts, ent_types, rel_types)
    except Exception as exc:
        logger.warning("rich-scan failed for ws=%s folder=%s: %s", workspace.id, folder.id, exc)
        raise HTTPException(status_code=502, detail=f"Semantica KG service error: {exc}")

    row = (db.query(RichKgScan)
           .filter(RichKgScan.workspace_id == workspace.id, RichKgScan.folder_id == folder.id).first())
    if row is None:
        row = RichKgScan(workspace_id=workspace.id, folder_id=folder.id)
        db.add(row)
    row.result = {"entities": entities, "relations": relations}
    row.entity_count = len(entities)
    row.relation_count = len(relations)
    row.doc_count = len(texts)
    row.ran_by = current_user.id
    row.ran_at = _dt.datetime.now(_dt.timezone.utc)
    db.commit(); db.refresh(row)
    _push_rich_to_graph(workspace, folder, entities, relations)   # queryable graph (#671), best-effort
    return _rich_scan_payload(row, folder)


@ws_router.get("/rich-scan")
async def ws_rich_scan_get(
    slug: str, folder_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The last saved rich-KG scan for a folder (atlas #669) — instant, no recompute. ``saved: false`` when
    the folder hasn't been scanned yet."""
    from ..models.rich_kg_scan import RichKgScan
    workspace = _workspace(slug, db, current_user)
    folder = _ws_folder(db, workspace, folder_id)
    row = (db.query(RichKgScan)
           .filter(RichKgScan.workspace_id == workspace.id, RichKgScan.folder_id == folder.id).first())
    return _rich_scan_payload(row, folder)


@ws_router.get("/rich-neighbors")
async def ws_rich_neighbors(
    slug: str, node: str, limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """1-hop neighborhood of a node in this workspace's rich graph (atlas #671) — powers node-expand +
    cross-folder queries. Returns {entities, relations} (the graph shape). 503 when graph-svc is unset."""
    workspace = _workspace(slug, db, current_user)
    if not settings.GRAPH_SVC_URL:
        raise HTTPException(status_code=503, detail="graph substrate not configured (GRAPH_SVC_URL unset)")
    nid = _rkg_id(node)
    if not nid:
        raise HTTPException(status_code=422, detail="node required")
    try:
        return semantica_ingest.rkg_neighbors(_rkg_ns(workspace), nid, limit)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"graph-svc error: {exc}")


@ws_router.get("/rich-search")
async def ws_rich_search(
    slug: str, q: str = "", limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Search entities across this workspace's rich graph (atlas #672) — the cross-folder explorer entry
    point. Returns {results:[{id,label,type,degree}]}. 503 when graph-svc is unset."""
    workspace = _workspace(slug, db, current_user)
    if not settings.GRAPH_SVC_URL:
        raise HTTPException(status_code=503, detail="graph substrate not configured (GRAPH_SVC_URL unset)")
    if not q.strip():
        return {"results": []}
    try:
        return semantica_ingest.rkg_search(_rkg_ns(workspace), q.strip(), limit)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"graph-svc error: {exc}")


class RichMergeBody(BaseModel):
    from_id: str
    into_id: str
    canonical: str = ""


@ws_router.get("/rich-dedup")
async def ws_rich_dedup(
    slug: str, limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Duplicate-entity suggestions over this workspace's rich graph (atlas #674) — the Semantica-side
    twin of the native /dedup, honouring the same #638 confidence/recall policy. Detection only."""
    workspace = _workspace(slug, db, current_user)
    if not settings.GRAPH_SVC_URL:
        raise HTTPException(status_code=503, detail="graph substrate not configured (GRAPH_SVC_URL unset)")
    policy = _resolve_policy(db, workspace=workspace)
    params = {"limit": limit, **_dedup_query(policy)}
    try:
        return semantica_ingest.rkg_dedup(_rkg_ns(workspace), params)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"graph-svc error: {exc}")


@ws_router.post("/rich-merge")
async def ws_rich_merge(
    slug: str, body: RichMergeBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Merge two rich-graph entities (atlas #674) — human-only (folding a vouched-for node reassigns
    accountability). Applies directly in the rich graph."""
    _require_human(current_user)
    workspace = _workspace(slug, db, current_user)
    if not settings.GRAPH_SVC_URL:
        raise HTTPException(status_code=503, detail="graph substrate not configured (GRAPH_SVC_URL unset)")
    if not body.from_id or not body.into_id or body.from_id == body.into_id:
        raise HTTPException(status_code=422, detail="from_id/into_id must be distinct and non-empty")
    try:
        return semantica_ingest.rkg_merge(_rkg_ns(workspace), body.from_id, body.into_id, body.canonical)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"graph-svc error: {exc}")


# ── Workspace-scoped glossary quality (atlas #629 workspace-first) — twins of the repo endpoints, so the
# glossary panel + governance address the workspace directly (repo is a later override). Merge/resolution
# proposals are workspace-scoped (repository_id null) and approved in the workspace Governance surface.
@ws_router.get("/dedup")
async def ws_dedup(
    slug: str,
    min_docs: int | None = Query(None, ge=1, le=20),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Suggested near-duplicate glossary merges for this workspace (atlas #636/#629). Detection only.
    Honours the workspace's resolved KG-quality policy (atlas #638): confidence floor, recall, evidence
    floor, band cut-off. Stored as this workspace's last dedup scan so the panel shows it without recomputing."""
    workspace = _workspace(slug, db, current_user)
    _require_graph()
    policy = _resolve_policy(db, workspace=workspace)
    md = min_docs if min_docs is not None else policy["min_docs"]
    params = {"namespace": _ns_ws(workspace), "min_docs": md, "limit": limit, **_dedup_query(policy)}
    result = _call("/dedup/suggest", params)
    _store_scan(db, workspace.id, "dedup", result, {"min_docs": md, "limit": limit},
                current_user.id)
    return result


@ws_router.get("/dedup/last")
async def ws_dedup_last(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """This workspace's stored last dedup scan (no recompute)."""
    workspace = _workspace(slug, db, current_user)
    return _last_scan(db, workspace.id, "dedup")


@ws_router.get("/dedup/shared-docs")
async def ws_dedup_shared_docs(
    slug: str, a: str, b: str, limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The documents mentioning BOTH terms of a dedup pair — the merge evidence (atlas #684)."""
    workspace = _workspace(slug, db, current_user)
    _require_graph()
    return {"docs": _resolve_shared_docs(db, _ns_ws(workspace), a, b, limit=limit)}


@ws_router.get("/terms/mention-docs")
async def ws_term_mention_docs(
    slug: str, term_id: str, limit: int = 200,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The documents a glossary term appears in (atlas #693) — repo-less-friendly twin."""
    workspace = _workspace(slug, db, current_user)
    _require_graph()
    return {"docs": _resolve_term_docs(db, _ns_ws(workspace), term_id, limit=limit)}


@ws_router.post("/dedup/merge", status_code=201)
async def ws_dedup_merge(
    slug: str, body: DedupMergeBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Propose folding one glossary term into another (atlas #637) — files a human-gated, workspace-scoped
    dedup_merge proposal, approved in the workspace Governance surface. Nothing merges on this call."""
    workspace = _workspace(slug, db, current_user)
    if not body.from_id or not body.into_id or body.from_id == body.into_id:
        raise HTTPException(status_code=422, detail="from_id/into_id must be distinct and non-empty")
    from ..models.proposal import Proposal
    prop = Proposal(
        repository_id=None, workspace_id=workspace.id,
        kind="dedup_merge", status="pending", proposed_by=current_user.id,
        rationale=f"Merge '{body.from_label or body.from_id}' → '{body.canonical}'",
        payload={"namespace": _ns_ws(workspace), "from_id": body.from_id, "into_id": body.into_id,
                 "canonical": body.canonical, "from_label": body.from_label, "into_label": body.into_label},
    )
    db.add(prop); db.commit(); db.refresh(prop)
    return {"proposal_id": str(prop.id), "status": prop.status, "kind": prop.kind}


@ws_router.get("/aliases")
async def ws_aliases(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Confirmed glossary merges applied to this workspace (atlas #637)."""
    workspace = _workspace(slug, db, current_user)
    from ..models.term_alias import TermAlias
    rows = (db.query(TermAlias).filter(TermAlias.workspace_id == workspace.id)
            .order_by(TermAlias.created_at.desc()).all())
    return {"aliases": [{"alias_term_id": r.alias_term_id, "canonical_term_id": r.canonical_term_id,
                         "alias_label": r.alias_label, "canonical_label": r.canonical_label,
                         "reason": r.reason,
                         "created_at": r.created_at.isoformat() if r.created_at else None}
                        for r in rows], "count": len(rows)}


@ws_router.delete("/aliases/{alias_term_id}")
async def ws_unmerge(
    slug: str, alias_term_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Undo a confirmed merge (atlas #637) — human-only."""
    _require_human(current_user)
    workspace = _workspace(slug, db, current_user)
    from ..models.term_alias import TermAlias
    row = (db.query(TermAlias).filter(TermAlias.workspace_id == workspace.id,
                                      TermAlias.alias_term_id == alias_term_id).first())
    if row is None:
        raise HTTPException(status_code=404, detail="alias not found")
    db.delete(row); db.commit()
    return {"status": "removed", "alias_term_id": alias_term_id}


@ws_router.get("/conflicts")
async def ws_conflicts(
    slug: str,
    min_docs: int | None = Query(None, ge=1, le=20),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Divergently-defined glossary terms for this workspace (atlas #639). Detection only. Honours the
    workspace's resolved KG-quality policy (atlas #638): conflict sensitivity + band cut-off. Stored as this
    workspace's last conflicts scan (GET .../conflicts/last) so the panel shows it without recomputing."""
    workspace = _workspace(slug, db, current_user)
    _require_graph()
    policy = _resolve_policy(db, workspace=workspace)
    md = min_docs if min_docs is not None else policy["min_docs"]
    docs = semantica_ingest.extract_doc_texts(db, str(workspace.id))
    resolved = semantica_ingest.workspace_resolution_ids(db, str(workspace.id))
    result = _call_post("/conflict/suggest",
                        {"namespace": _ns_ws(workspace), "documents": docs, "min_docs": md,
                         "limit": limit, "resolved": resolved, **_conflict_body(policy)})
    result = _enrich_conflict_docs(db, _ns_ws(workspace), result)  # link source docs (atlas #685)
    _store_scan(db, workspace.id, "conflicts", result, {"min_docs": md, "limit": limit},
                current_user.id)
    return result


@ws_router.get("/conflicts/last")
async def ws_conflicts_last(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """This workspace's stored last conflicts scan (no recompute)."""
    workspace = _workspace(slug, db, current_user)
    return _last_scan(db, workspace.id, "conflicts")


@ws_router.post("/conflicts/resolve", status_code=201)
async def ws_conflicts_resolve(
    slug: str, body: ConflictResolveBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Propose resolving a divergent-definition conflict (atlas #641) — workspace-scoped, human-gated."""
    workspace = _workspace(slug, db, current_user)
    if not body.term_id or not body.canonical_definition.strip():
        raise HTTPException(status_code=422, detail="term_id and canonical_definition are required")
    from ..models.proposal import Proposal
    prop = Proposal(
        repository_id=None, workspace_id=workspace.id,
        kind="conflict_resolution", status="pending", proposed_by=current_user.id,
        rationale=f"Resolve '{body.label or body.term_id}': {body.canonical_definition[:200]}",
        payload={"namespace": _ns_ws(workspace), "term_id": body.term_id, "label": body.label,
                 "canonical_definition": body.canonical_definition},
    )
    db.add(prop); db.commit(); db.refresh(prop)
    return {"proposal_id": str(prop.id), "status": prop.status, "kind": prop.kind}


@ws_router.get("/conflicts/resolutions")
async def ws_conflict_resolutions(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Resolved glossary conflicts for this workspace (atlas #641)."""
    workspace = _workspace(slug, db, current_user)
    from ..models.term_resolution import TermResolution
    rows = (db.query(TermResolution).filter(TermResolution.workspace_id == workspace.id)
            .order_by(TermResolution.created_at.desc()).all())
    return {"resolutions": [{"term_id": r.term_id, "label": r.label,
                             "canonical_definition": r.canonical_definition, "reason": r.reason,
                             "created_at": r.created_at.isoformat() if r.created_at else None}
                            for r in rows], "count": len(rows)}


@ws_router.delete("/conflicts/resolutions/{term_id}")
async def ws_conflict_unresolve(
    slug: str, term_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Undo a conflict resolution (atlas #641) — human-only."""
    _require_human(current_user)
    workspace = _workspace(slug, db, current_user)
    from ..models.term_resolution import TermResolution
    row = (db.query(TermResolution).filter(TermResolution.workspace_id == workspace.id,
                                           TermResolution.term_id == term_id).first())
    if row is None:
        raise HTTPException(status_code=404, detail="resolution not found")
    db.delete(row); db.commit()
    return {"status": "removed", "term_id": term_id}


# ── KG quality & governance policy config (atlas #638) ────────────────────────────────────────────────

class PolicyUpdateBody(BaseModel):
    # All knobs optional — only the ones supplied are set (None ⇒ leave as-is / inherit). The web panel
    # sends the full set. `reason` is required: every policy change writes actor + reason to the audit log.
    dedup_confidence_floor: float | None = None
    dedup_jaccard: float | None = None
    dedup_acronym_blocking: bool | None = None
    dedup_containment_blocking: bool | None = None
    min_docs: int | None = None
    band_high: float | None = None
    conflict_confidence_floor: float | None = None
    # Glossary-grounded generation knobs (atlas #687).
    glossary_grounding: str | None = None
    glossary_scope: str | None = None
    glossary_binding: str | None = None
    glossary_include_aliases: bool | None = None
    glossary_autocheck: bool | None = None
    glossary_autopropose: bool | None = None
    reason: str = ""
    reset_to_default: bool = False    # null every knob → revert this scope to the inherited defaults


def _policy_payload(db: Session, workspace, row) -> dict:
    from ..models.graph_quality_config import GRAPH_QUALITY_DEFAULTS, resolve_graph_quality_policy
    uname = None
    if row is not None and row.updated_by:
        u = db.query(User).filter(User.id == row.updated_by).first()
        uname = u.username if u else None
    return {
        "effective": resolve_graph_quality_policy(db, workspace=workspace),
        "workspace_overrides": row.overrides() if row is not None else {},
        "defaults": dict(GRAPH_QUALITY_DEFAULTS),
        "updated_by_username": uname,
        "updated_at": row.updated_at.isoformat() if (row is not None and row.updated_at) else None,
    }


@ws_router.get("/config")
async def ws_graph_config(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """This workspace's resolved KG-quality policy (atlas #638) — the effective knobs, the workspace's own
    overrides, and the system defaults. Readable by any workspace member; editing is owner-only (PUT)."""
    workspace = _workspace(slug, db, current_user)
    from ..models.graph_quality_config import GraphQualityConfig
    row = db.query(GraphQualityConfig).filter(GraphQualityConfig.workspace_id == workspace.id).first()
    return _policy_payload(db, workspace, row)


@ws_router.put("/config")
async def ws_graph_config_update(
    slug: str, body: PolicyUpdateBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Update this workspace's KG-quality policy (atlas #638) — workspace owner only. Confidence gates
    VISIBILITY/ordering of findings; it never gates auto-apply (merges/resolutions stay human-applied via
    governance — accountability-sits-with-humans). Every change records actor + reason in the audit log."""
    workspace = _workspace(slug, db, current_user)
    _require_ws_owner(workspace, current_user)
    if not body.reason.strip():
        raise HTTPException(status_code=422, detail="a reason is required for a policy change")

    from ..models.graph_quality_config import (
        GraphQualityConfig, GraphQualityConfigAudit, GRAPH_QUALITY_FIELDS, GRAPH_QUALITY_BOUNDS,
        GRAPH_QUALITY_ENUMS, GRAPH_QUALITY_DEFAULTS, _coerce,
    )

    # Validate every supplied knob against its bounds (numeric) or allowed values (enum) before touching.
    supplied = {f: getattr(body, f) for f in GRAPH_QUALITY_FIELDS if getattr(body, f) is not None}
    for f, v in supplied.items():
        lo, hi = GRAPH_QUALITY_BOUNDS.get(f, (None, None))
        if lo is not None and not (lo <= v <= hi):
            raise HTTPException(status_code=422, detail=f"{f} must be between {lo} and {hi}")
        allowed = GRAPH_QUALITY_ENUMS.get(f)
        if allowed is not None and v not in allowed:
            raise HTTPException(status_code=422, detail=f"{f} must be one of {list(allowed)}")

    row = db.query(GraphQualityConfig).filter(GraphQualityConfig.workspace_id == workspace.id).first()
    if row is None:
        row = GraphQualityConfig(workspace_id=workspace.id)
        db.add(row)

    changes: dict = {}
    if body.reset_to_default:
        for f in GRAPH_QUALITY_FIELDS:
            old = _coerce(f, getattr(row, f))
            if old is not None:
                changes[f] = {"from": old, "to": None}
            setattr(row, f, None)
    else:
        for f, v in supplied.items():
            old = _coerce(f, getattr(row, f))
            if old != v:
                changes[f] = {"from": old, "to": v}
            setattr(row, f, v)

    # Guardrail: the high band must sit above the floors, else "needs-review" collapses to nothing.
    # Compute from the pending row in-memory (the session may run with autoflush off).
    effective = dict(GRAPH_QUALITY_DEFAULTS); effective.update(row.overrides())
    if effective["band_high"] <= effective["dedup_confidence_floor"] or \
       effective["band_high"] <= effective["conflict_confidence_floor"]:
        db.rollback()
        raise HTTPException(status_code=422,
                            detail="band_high must be greater than the dedup/conflict confidence floors")

    row.updated_by = current_user.id
    if changes:
        db.add(GraphQualityConfigAudit(workspace_id=workspace.id, changed_by=current_user.id,
                                       reason=body.reason.strip(), changes=changes))
    db.commit(); db.refresh(row)
    return _policy_payload(db, workspace, row)


@ws_router.get("/config/audit")
async def ws_graph_config_audit(
    slug: str,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The policy change history (atlas #638) — actor + reason + before/after diff. Owner-only."""
    workspace = _workspace(slug, db, current_user)
    _require_ws_owner(workspace, current_user)
    from ..models.graph_quality_config import GraphQualityConfigAudit
    rows = (db.query(GraphQualityConfigAudit)
            .filter(GraphQualityConfigAudit.workspace_id == workspace.id)
            .order_by(GraphQualityConfigAudit.created_at.desc()).limit(limit).all())
    users = {u.id: u.username for u in db.query(User).filter(
        User.id.in_([r.changed_by for r in rows if r.changed_by])).all()} if rows else {}
    return {"audit": [{"changed_by_username": users.get(r.changed_by), "reason": r.reason,
                       "changes": r.changes,
                       "created_at": r.created_at.isoformat() if r.created_at else None}
                      for r in rows], "count": len(rows)}
