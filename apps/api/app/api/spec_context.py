"""Spec Context — a Glean-for-this-spec surface (atlas #302).

Two endpoints powering the Builder's "Context" tab for a spec document:

* ``GET  /documents/{doc_id}/context`` — the spec's neighborhood: referenced docs, backlinks, linked
  issues (+ their PRs) and sections/AC counts, returned both grouped (for the list) and as
  ``nodes``/``edges`` (for the graph).
* ``POST /documents/{doc_id}/ask``     — a grounded Q&A: answers a question using ONLY the spec and
  its referenced docs, citing by title.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.access import ensure_repo_access
from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.document import Document, DocumentRevision, SpecSection, AcceptanceCriterion
from ..models.issue import Issue
from ..models.linked_pr import LinkedPullRequest
from ..models.reference import issue_document_table, document_reference_table

router = APIRouter()


def _repo_or_404(owner: str, repo: str, db: Session, user: User) -> Repository:
    repository = (
        db.query(Repository).join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo).first()
    )
    if not repository:
        raise HTTPException(status_code=404, detail="Repository not found")
    ensure_repo_access(repository, user, db)
    return repository


def _doc_or_404(db: Session, repository: Repository, doc_id: str) -> Document:
    doc = db.query(Document).filter(
        Document.id == doc_id, Document.repository_id == repository.id,
    ).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


def _content_text(db: Session, doc: Document) -> str:
    if not doc.current_revision_id:
        return ""
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    return ((rev.content_text if rev else "") or "")


def _ref_ids(db: Session, doc: Document) -> list:
    """Docs this spec references (outgoing edges)."""
    return [r[0] for r in db.query(document_reference_table.c.referenced_document_id)
            .filter(document_reference_table.c.document_id == doc.id).all()]


@router.get("/documents/{doc_id}/context")
async def spec_context(
    owner: str, repo: str, doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The active spec's neighborhood — grouped lists + a nodes/edges graph."""
    repository = _repo_or_404(owner, repo, db, current_user)
    doc = _doc_or_404(db, repository, doc_id)

    ref_ids = _ref_ids(db, doc)
    back_ids = [r[0] for r in db.query(document_reference_table.c.document_id)
                .filter(document_reference_table.c.referenced_document_id == doc.id).all()]

    def _docs(ids):
        if not ids:
            return []
        rows = db.query(Document.id, Document.title).filter(Document.id.in_(ids)).all()
        return [{"id": str(i), "title": t or "Untitled"} for i, t in rows]

    references = _docs(ref_ids)
    backlinks = _docs(back_ids)

    sections = []
    for sec in db.query(SpecSection).filter(SpecSection.document_id == doc.id).order_by(SpecSection.position).all():
        ac_count = db.query(AcceptanceCriterion).filter(AcceptanceCriterion.section_id == sec.id).count()
        sections.append({"id": str(sec.id), "title": sec.title, "ac_count": ac_count})

    issue_ids = [r[0] for r in db.query(issue_document_table.c.issue_id)
                 .filter(issue_document_table.c.document_id == doc.id).all()]
    issues = []
    if issue_ids:
        for iss in db.query(Issue).filter(Issue.id.in_(issue_ids)).all():
            prs = db.query(LinkedPullRequest).filter(LinkedPullRequest.issue_id == iss.id).all()
            issues.append({
                "number": iss.number, "title": iss.title,
                "state": iss.state.value if hasattr(iss.state, "value") else str(iss.state),
                "prs": [{"number": p.github_pr_number, "url": p.github_pr_url,
                         "title": p.title, "state": p.state} for p in prs],
            })

    # Graph: spec at the center; docs/issues/PRs around it. Sections stay in the list to avoid clutter.
    spec_node = f"spec:{doc.id}"
    nodes = [{"id": spec_node, "type": "spec", "label": doc.title or "Spec"}]
    edges = []
    seen = {spec_node}

    def _add(nid, node):
        if nid not in seen:
            nodes.append(node)
            seen.add(nid)

    for d in references:
        nid = f"doc:{d['id']}"
        _add(nid, {"id": nid, "type": "doc", "label": d["title"], "href": f"/{owner}/{repo}/docs/{d['id']}"})
        edges.append({"source": spec_node, "target": nid, "kind": "references"})
    for d in backlinks:
        nid = f"doc:{d['id']}"
        _add(nid, {"id": nid, "type": "doc", "label": d["title"], "href": f"/{owner}/{repo}/docs/{d['id']}"})
        edges.append({"source": nid, "target": spec_node, "kind": "references"})
    for iss in issues:
        nid = f"issue:{iss['number']}"
        _add(nid, {"id": nid, "type": "issue", "label": f"#{iss['number']} {iss['title']}",
                   "href": f"/{owner}/{repo}/issues/{iss['number']}"})
        edges.append({"source": nid, "target": spec_node, "kind": "implements"})
        for pr in iss["prs"]:
            pid = f"pr:{pr['number']}"
            _add(pid, {"id": pid, "type": "pr", "label": f"PR #{pr['number']}", "href": pr["url"]})
            edges.append({"source": pid, "target": nid, "kind": "pr"})

    return {
        "document": {"id": str(doc.id), "title": doc.title},
        "references": references,
        "backlinks": backlinks,
        "sections": sections,
        "issues": issues,
        "nodes": nodes,
        "edges": edges,
    }


class AskRequest(BaseModel):
    question: str


def _decision_trail(db: Session, doc: Document) -> tuple[list, list]:
    """The AI's build-time DECISION TRAIL for /ask (atlas #401), so it can answer 'why/what did we
    decide' — not just what the spec says. Returns (blocks, citations):
      • Decisions   — answered clarifying questions (the choices made).
      • Grounding   — what the last draft was built on ({specs, code, issues}).
      • Reasoning   — the thinking from this doc's recent spec_writer runs.
    Every source is guarded; a failure just drops that block."""
    from ..models.agent_trace import AgentRun, AgentTraceEvent
    blocks, cites = [], []

    try:
        from ..services import spec_questions
        qa = spec_questions.answered_pairs(db, doc.id)
        if qa:
            blocks.append("### Decisions (answered clarifying questions)\n"
                          + "\n".join(f"- Q: {a['question']}\n  A: {a['answer']}" for a in qa))
            cites.append("Decisions")
    except Exception:
        pass

    g = getattr(doc, "grounding", None)
    if isinstance(g, dict) and any(g.values()):
        blocks.append("### Grounding (context the draft was built on)\n"
                      + ", ".join(f"{v} {k}" for k, v in g.items() if v))
        cites.append("Grounding")

    try:
        runs = (db.query(AgentRun)
                .filter(AgentRun.runtime == "spec_writer",
                        AgentRun.engine_input["document_id"].astext == str(doc.id))
                .order_by(AgentRun.started_at.desc().nullslast()).limit(3).all())
        reasoning = []
        for r in runs:
            evs = (db.query(AgentTraceEvent)
                   .filter(AgentTraceEvent.run_id == r.id, AgentTraceEvent.type == "thinking").all())
            think = " ".join((e.preview or "") for e in evs).strip()
            if think:
                reasoning.append(f"- {(r.outcome or 'draft')[:80]}: {think[:800]}")
        if reasoning:
            blocks.append("### Writer reasoning (why the draft turned out this way)\n"
                          + "\n".join(reasoning))
            cites.append("Writer reasoning")
    except Exception:
        pass

    return blocks, cites


def _acceptance_criteria(db: Session, doc: Document) -> tuple[list, list]:
    """The spec's structured sections + acceptance criteria (atlas #263 follow-up), so /ask can
    answer precisely about ACs (how many, which, status) even when the spec body is long enough to be
    truncated or the ACs live as structured rows rather than inline text. Returns (blocks, citations)."""
    secs = (db.query(SpecSection)
            .filter(SpecSection.document_id == doc.id)
            .order_by(SpecSection.position).all())
    lines, total = [], 0
    for sec in secs:
        acs = (db.query(AcceptanceCriterion)
               .filter(AcceptanceCriterion.section_id == sec.id)
               .order_by(AcceptanceCriterion.ref).all())
        for ac in acs:
            total += 1
            status = ac.status.value if hasattr(ac.status, "value") else str(ac.status)
            ref = (ac.ref or f"AC-{total}").strip()
            lines.append(f"- {ref} · {sec.title} [{status}]: {ac.description}")
    if total == 0:
        return [], []
    block = (f"### Acceptance criteria ({total} total, across {len(secs)} sections)\n"
             + "\n".join(lines))
    return [block], ["Acceptance criteria"]


@router.post("/documents/{doc_id}/ask")
async def spec_ask(
    owner: str, repo: str, doc_id: str,
    body: AskRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Grounded Q&A: answer using ONLY the spec + its referenced docs + its structured acceptance
    criteria + the AI's build-time decision trail (clarifying Q&A, grounding, writer reasoning),
    cited by title. Read-only — never modifies."""
    repository = _repo_or_404(owner, repo, db, current_user)
    doc = _doc_or_404(db, repository, doc_id)
    question = (body.question or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="empty question")

    # Sources: the spec itself + its outgoing references (bounded).
    sources = [(doc.title, _content_text(db, doc))]
    ref_ids = _ref_ids(db, doc)
    if ref_ids:
        for ref in db.query(Document).filter(Document.id.in_(ref_ids)).all():
            sources.append((ref.title, _content_text(db, ref)))

    blocks, citations = [], []
    for title, text in sources:
        text = (text or "").strip()
        if not text:
            continue
        blocks.append(f"### {title}\n{text[:12000]}")
        citations.append(title)

    # Structured sections + acceptance criteria — authoritative for AC count/list/status, and robust
    # when the spec body is long enough to be truncated above.
    ac_blocks, ac_cites = _acceptance_criteria(db, doc)
    blocks += ac_blocks
    citations += ac_cites

    # Widen grounding to the AI's decision trail so /ask can answer "why/what did we decide".
    trail_blocks, trail_cites = _decision_trail(db, doc)
    blocks += trail_blocks
    citations += trail_cites

    if not blocks:
        return {"answer": "There's no content in this spec, its references, or its decision trail yet "
                          "to answer from.", "citations": []}

    from ..services import ai_stage_resolver
    from ..services.llm import call_llm
    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
    if not creds.api_key:
        return {"answer": "Ask isn't configured for this workspace yet — set an Anthropic API key in "
                          "workspace settings to enable grounded answers.", "citations": []}

    system = (
        "You answer questions about a product spec AND how it was built, using ONLY the provided "
        "material — the spec, its references, its acceptance criteria, and its decision trail "
        "(answered clarifying questions, what it was grounded on, and the writer's reasoning). Be "
        "concise, cite the sources you used "
        "inline like (Title), and if the answer isn't in the material, say so plainly — do not invent."
    )
    user = f"Material:\n\n{chr(10).join(blocks)}\n\n---\nQuestion: {question}"
    answer = (call_llm(system, user, model=creds.model, api_key=creds.api_key) or "").strip()
    return {"answer": answer or "Couldn't produce an answer right now — try again.", "citations": citations}
