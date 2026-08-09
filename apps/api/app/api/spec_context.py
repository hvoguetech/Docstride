"""Spec Context — a Glean-for-this-spec surface (atlas #302).

Two endpoints powering the Builder's "Context" tab for a spec document:

* ``GET  /documents/{doc_id}/context`` — the spec's neighborhood: referenced docs, backlinks, linked
  issues (+ their PRs) and sections/AC counts, returned both grouped (for the list) and as
  ``nodes``/``edges`` (for the graph).
* ``POST /documents/{doc_id}/ask``     — a grounded Q&A: answers a question using ONLY the spec and
  its referenced docs, citing by title.
"""

from __future__ import annotations

import logging
import re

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

logger = logging.getLogger(__name__)

# Route a question to the structured graph (exact SQL over kb.* views) instead of RAG when it is BOTH
# an aggregate/attribution/enumeration intent AND about an entity the graph serves — and is NOT about
# acceptance criteria / sections (those are doc-scoped and answered by the semantic path's spec-vs-
# story AC block). Deliberately conservative: a miss just uses the normal RAG path.
_KB_INTENT = re.compile(
    r"\b(how many|number of|count|which user|who (made|wrote|left|resolved|created|commented|reviewed|"
    r"authored|opened|closed)|list (all|the|every|each)|most|fewest|top \d+|average|avg|earliest|latest|"
    r"(per|by) (user|author|date|day|week|month)|unresolved|resolved by|how much|"
    r"when (did|was|were|has|have|do|does)|(on )?(what|which) (date|day|week|month)|over time|"
    r"since|before|after|between)\b",
    re.IGNORECASE,
)
# Every entity the kb.* views expose (migration 0101): issues/comments, documents, doc reviews,
# spec sections, acceptance criteria, activity/events, mentions, and the people/agents on them.
_KB_ENTITY = re.compile(
    r"\b(comment|comments|reply|replies|issue|issues|ticket|tickets|review|reviews|reviewer|reviewers|"
    r"resolver|activity|event|events|mention|mentions|user|users|author|authors|contributor|contributors|"
    r"assignee|assignees|agent|agents|document|documents|doc|docs|spec|specs|section|sections|"
    r"milestone|milestones|criteri(?:on|a)|acs?)\b",
    re.IGNORECASE,
)
# Keep genuinely semantic / authoring questions on the RAG path even when they mention an entity and
# an intent-ish word — a content VERB ("explain/summarize/rewrite/what does…say") signals the reader
# wants prose from the spec, not a row count. (Replaces the old entity-based exclude of section/AC,
# which wrongly blocked AC/section *analytics* like "how many ACs are unmet".)
_KB_EXCLUDE = re.compile(
    r"\b(explain|describe|summari[sz]e|rewrite|draft|clarify|improve|what does|why should|why would|"
    r"how should)\b",
    re.IGNORECASE,
)


def _looks_structured(question: str) -> bool:
    q = question or ""
    if _KB_EXCLUDE.search(q):
        return False
    return bool(_KB_INTENT.search(q) and _KB_ENTITY.search(q))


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
    # Prior turns of THIS Ask conversation (Builder Context chat), oldest→newest, so follow-up
    # questions ("and rate limits?") resolve against what was already asked/answered. Bounded +
    # best-effort: each turn is {role: "user"|"assistant", content: str}; ignored if malformed.
    history: list[dict] | None = None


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


def _acceptance_criteria(db: Session, doc: Document, story_cap: int = 80) -> tuple[list, list]:
    """The spec's structured acceptance criteria (atlas #263 follow-up), so /ask can answer precisely
    about ACs (how many, which, status) even when the body is truncated or the ACs live as structured
    rows rather than inline text.

    Crucially, this SEPARATES two different notions that otherwise get conflated into one misleading
    count: the spec's OWN acceptance criteria (sections with no linked issue) vs. the per-story
    criteria produced when the spec is decomposed into a plan (each story is a SpecSection with
    ``linked_issue_id`` set — see documents._persist_story_acs). Asked "how many ACs does this spec
    have?", the answer is the former; the latter are plan/build-unit criteria. Returns (blocks, cites)."""
    def _status(ac) -> str:
        return ac.status.value if hasattr(ac.status, "value") else str(ac.status)

    def _acs_for(sec):
        return (db.query(AcceptanceCriterion)
                .filter(AcceptanceCriterion.section_id == sec.id)
                .order_by(AcceptanceCriterion.ref).all())

    secs = (db.query(SpecSection)
            .filter(SpecSection.document_id == doc.id)
            .order_by(SpecSection.position).all())
    spec_secs = [s for s in secs if s.linked_issue_id is None]
    story_secs = [s for s in secs if s.linked_issue_id is not None]

    # Spec-level ACs (the contract): sections not tied to a decomposed story.
    spec_lines, spec_total = [], 0
    for sec in spec_secs:
        for ac in _acs_for(sec):
            spec_total += 1
            ref = (ac.ref or f"AC-{spec_total}").strip()
            spec_lines.append(f"- {ref} · {sec.title} [{_status(ac)}]: {ac.description}")

    # Story-level ACs (the plan): per build-unit, tagged with their issue number for traceability.
    issue_no = {}
    if story_secs:
        ids = [s.linked_issue_id for s in story_secs]
        issue_no = {i.id: i.number for i in db.query(Issue).filter(Issue.id.in_(ids)).all()}
    story_lines, story_total = [], 0
    for sec in story_secs:
        tag = f" (Issue #{issue_no[sec.linked_issue_id]})" if sec.linked_issue_id in issue_no else ""
        for ac in _acs_for(sec):
            story_total += 1
            if len(story_lines) < story_cap:
                ref = (ac.ref or f"AC-{story_total}").strip()
                story_lines.append(f"- {ref} · {sec.title}{tag} [{_status(ac)}]: {ac.description}")

    if spec_total == 0 and story_total == 0:
        return [], []

    parts = []
    if story_total:
        parts.append(
            f"### Acceptance criteria\nThis spec defines **{spec_total}** acceptance criteria of its "
            f"own. It is also decomposed into **{len(story_secs)}** planned build units carrying "
            f"**{story_total}** story-level criteria. When asked simply how many ACs the spec has, the "
            f"answer is the {spec_total} spec-level criteria below.")
    else:
        parts.append(f"### Acceptance criteria\nThis spec defines **{spec_total}** acceptance criteria.")

    if spec_lines:
        parts.append(f"#### Spec acceptance criteria ({spec_total})\n" + "\n".join(spec_lines))
    if story_lines:
        omitted = story_total - len(story_lines)
        head = f"#### Story-level criteria ({story_total} across {len(story_secs)} planned build units)"
        if omitted > 0:
            head += f" — showing {len(story_lines)}, {omitted} more omitted"
        parts.append(head + "\n" + "\n".join(story_lines))

    return ["\n\n".join(parts)], ["Acceptance criteria"]


def _retrieved_context(
    db: Session, repository: Repository, doc: Document, ref_ids: list, question: str,
    budget_tokens: int = 3000, max_items: int = 8, min_relevance: float = 0.5,
) -> tuple[list, list]:
    """Corpus-wide grounding for /ask (atlas #263): the most relevant chunks from across the repo's
    document knowledgebase (hybrid pgvector-cosine + keyword, via context_assembly), so /ask can
    answer from any relevant doc — not only this spec's direct reference graph. Excludes the spec and
    its references (already included in full). A cross-encoder reranker (services.reranker) sharpens
    precision when configured; ``min_relevance`` is the fallback floor when it isn't (sibling specs
    share generic vocabulary — "acceptance criteria", "audit" — so a low bar surfaces unrelated docs
    as noise). Best-effort + fail-open: any error → ([], [])."""
    try:
        from ..services import context_assembly
        # Fetch a LARGER candidate pool than we'll emit, so the cross-encoder reranker has room to
        # reorder (it trims back to max_items). With rerank off we fall back to relevance ordering.
        result = context_assembly.assemble(
            db, repository_id=repository.id, workspace_id=repository.workspace_id,
            query=question, budget_tokens=max(budget_tokens, 8000),
        )
    except Exception:  # pragma: no cover - retrieval is best-effort; never break /ask
        return [], []

    exclude = {str(doc.id), *(str(r) for r in ref_ids)}
    cands = [it for it in result.get("items", [])
             if it.get("source_document_id") and str(it["source_document_id"]) not in exclude]
    if not cands:
        return [], []

    # Cross-encoder rerank (atlas #263): re-score each (question, chunk) pair jointly for precision,
    # so loosely-related chunks that merely share vocabulary drop out. Fail-open — when rerank is
    # unconfigured or errors it returns None and we fall back to the bi-encoder relevance floor.
    from ..services import reranker
    from ..core.config import settings
    texts = [
        "\n".join(p for p in (it.get("document_title"), it.get("heading"), it.get("content")) if p)
        for it in cands
    ]
    ranked = reranker.rerank(question, texts, top_n=max_items)
    if ranked is not None:
        chosen = [cands[i] for i, score in ranked if score >= settings.RERANK_MIN_SCORE][:max_items]
    else:
        chosen = [it for it in cands
                  if it.get("relevance") is None or it.get("relevance") >= min_relevance][:max_items]
    if not chosen:
        return [], []

    lines, cites = [], []
    for it in chosen:
        title = it.get("document_title") or "Untitled"
        heading = it.get("heading")
        label = f"{title} — {heading}" if heading else title
        lines.append(f"#### {label}\n{it.get('content') or ''}")
        if title not in cites:
            cites.append(title)
    return ["### Related context from the knowledgebase\n" + "\n\n".join(lines)], cites


def _related_issues(
    db: Session, repository: Repository, question: str,
    top_k: int = 5, min_score: float = 0.6, max_body: int = 1200,
) -> tuple[list, list]:
    """Issue-side grounding for /ask (atlas #204): the issues most semantically related to the
    question (embedding cosine), so /ask can answer from tracked work — bugs, tasks, their
    discussion. Embeddings-only + fail-open: no embed key / no issue embeddings → ([], [])."""
    try:
        from ..services import issue_similarity
        hits = issue_similarity.similar_to_text(db, repository.id, question, None, top_k=top_k, min_score=min_score)
    except Exception:  # pragma: no cover - best-effort; never break /ask
        return [], []
    if not hits:
        return [], []
    numbers = [h["number"] for h in hits]
    by_number = {
        iss.number: iss for iss in db.query(Issue).filter(
            Issue.repository_id == repository.id, Issue.number.in_(numbers)
        ).all()
    }
    lines, cites = [], []
    for h in hits:
        iss = by_number.get(h["number"])
        if iss is None:
            continue
        head = f"#### Issue #{iss.number}: {iss.title} [{h.get('status') or 'open'}]"
        body = (getattr(iss, "body", None) or "").strip()
        lines.append(f"{head}\n{body[:max_body]}" if body else head)
        cites.append(f"Issue #{iss.number}")
    if not lines:
        return [], []
    return ["### Related issues\n" + "\n\n".join(lines)], cites


@router.post("/documents/{doc_id}/ask")
async def spec_ask(
    owner: str, repo: str, doc_id: str,
    body: AskRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Grounded Q&A: answer using the spec + its referenced docs + its structured acceptance criteria
    + the AI's build-time decision trail + the most relevant chunks retrieved from across the repo's
    document knowledgebase + the issues most related to the question, cited by title / issue number.
    Read-only — never modifies."""
    repository = _repo_or_404(owner, repo, db, current_user)
    doc = _doc_or_404(db, repository, doc_id)
    question = (body.question or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="empty question")

    # Router: a "how many / who / which user / list …" question is relational, not semantic — answer it
    # from the structured project graph (exact SQL over kb.* views) instead of RAG. Guarded + fail-open:
    # on any error / no result we fall through to the semantic path below, so /ask never regresses.
    if _looks_structured(question):
        try:
            from ..services import ai_stage_resolver, kb_query
            creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
            data = kb_query.answer(db, question, repository, creds=creds, document=doc)
            if not data.get("error"):
                return {"answer": data.get("answer", ""),
                        "citations": data.get("citations", ["Project data"]),
                        "sql": data.get("sql"), "row_count": data.get("row_count"), "mode": "data"}
        except Exception:  # pragma: no cover - structured path is best-effort; fall back to semantic
            logger.debug("structured /ask path failed; falling back to semantic", exc_info=True)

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

    # Widen to the whole repo knowledgebase: hybrid (semantic + keyword) retrieval over every doc, so
    # /ask can answer from context beyond this spec's direct reference graph.
    retrieved_blocks, retrieved_cites = _retrieved_context(db, repository, doc, ref_ids, question)
    blocks += retrieved_blocks

    # And from tracked work: the issues most semantically related to the question.
    issue_blocks, issue_cites = _related_issues(db, repository, question)
    blocks += issue_blocks

    for c in retrieved_cites + issue_cites:
        if c not in citations:
            citations.append(c)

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
        "material — the spec, its references, its acceptance criteria, its decision trail (answered "
        "clarifying questions, what it was grounded on, and the writer's reasoning), related context "
        "retrieved from the repository's document knowledgebase, and related issues (tracked work). "
        "Be concise, cite the sources you used "
        "inline like (Title), and if the answer isn't in the material, say so plainly — do not invent."
    )
    # Fold in a bounded transcript of the ongoing Ask conversation so follow-ups resolve. The answer
    # still must come ONLY from Material — history is context for the QUESTION, not a new source.
    convo = ""
    if body.history:
        lines = []
        for turn in body.history[-6:]:
            if not isinstance(turn, dict):
                continue
            content = (turn.get("content") or "").strip()
            if not content:
                continue
            who = "User" if (turn.get("role") == "user") else "Assistant"
            lines.append(f"{who}: {content[:800]}")
        if lines:
            convo = "Conversation so far (context for the follow-up; do NOT treat as source material):\n" \
                    + "\n".join(lines) + "\n\n"
    user = f"Material:\n\n{chr(10).join(blocks)}\n\n---\n{convo}Question: {question}"
    answer = (call_llm(system, user, model=creds.model, api_key=creds.api_key) or "").strip()
    return {"answer": answer or "Couldn't produce an answer right now — try again.", "citations": citations}


@router.post("/kb/ask")
async def kb_ask(
    owner: str, repo: str,
    body: AskRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Runtime NL->SQL over the structured project graph (atlas #263): answer a relational/aggregate
    question ("which user made which comment, how many, who resolved them") by having the model write a
    read-only SELECT over the tenant-scoped kb.* views, execute it, and summarize the rows. Repo-scoped
    (RBAC via _repo_or_404); read-only. Returns {answer, sql, columns, rows, row_count, citations}."""
    repository = _repo_or_404(owner, repo, db, current_user)
    question = (body.question or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="empty question")
    from ..services import ai_stage_resolver, kb_query
    creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
    return kb_query.answer(db, question, repository, creds=creds)
