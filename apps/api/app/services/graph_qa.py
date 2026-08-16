"""Natural-language Q&A over the knowledge graph (atlas #633, epic #625) — the graph analog of
``kb_query`` (NL→SQL). Instead of SQL over Postgres views, a free-text question is answered by *graph
traversal* on the Atlas-owned graph-svc:

    question → LLM router (intent + subject) → resolve subject to a tenant graph node → run the traversal
    (impact / provenance / coverage / hotspots) → LLM synthesizes a grounded answer citing the result.

  impact      "if we remove X, what's affected?"    → downstream blast radius (graph-svc /impact)
  provenance  "why does X exist? what led to it?"    → upstream ancestry     (graph-svc /provenance)
  coverage    "where are the gaps?"                  → structural gaps       (graph-svc /coverage)
  hotspots    "what's most load-bearing / risky?"    → centrality            (graph-svc /hotspots)

Grounded: the synthesis model may use ONLY the traversal result (already tenant-scoped). Fail-open at
every edge — no LLM key / graph not configured / no match / graph-svc error → a clean message, never a
crash or a leak. The subject is resolved against Atlas Postgres (authoritative for labels), then mapped
to the namespaced node id ``ws_<workspace_id>:<uuid>`` so it lines up with the graph.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Optional

from sqlalchemy import text

from ..core.config import settings
from . import semantica_ingest

logger = logging.getLogger(__name__)

_VALID_INTENTS = {"impact", "provenance", "coverage", "hotspots"}

_ROUTER_SYSTEM = (
    "You route a question about a software project to ONE knowledge-graph operation. Return STRICT JSON: "
    '{"intent": "impact|provenance|coverage|hotspots|unknown", "subject": "<the specific thing the '
    'question is about, verbatim noun phrase, or empty>"}. '
    "intent=impact for 'if we remove/change X what breaks/what's affected/what depends on X'. "
    "intent=provenance for 'why does X exist / where did X come from / what led to X / what is X for'. "
    "intent=coverage for gaps/missing tests/untested/no PR/accountability. "
    "intent=hotspots for most important/load-bearing/central/riskiest areas. "
    "subject is required for impact & provenance (the X); empty for coverage & hotspots. "
    "Return ONLY the JSON."
)

_ANSWER_SYSTEM = (
    "You answer a question about a software project using ONLY the graph query result provided (it is "
    "authoritative and already scoped to this project). Be concise and specific — name the entities and "
    "counts from the result. For impact, state what's downstream/affected by type. For provenance, "
    "narrate the upstream chain (what contains/leads to it), nearest first. If the result is empty, say "
    "the graph shows no connections for that item. Never invent nodes or numbers beyond the result."
)


def _extract_json(raw: Optional[str]) -> dict:
    if not raw:
        return {}
    s = raw.strip()
    m = re.search(r"```(?:json)?\s*(.+?)```", s, re.DOTALL | re.IGNORECASE)
    if m:
        s = m.group(1).strip()
    m = re.search(r"\{.*\}", s, re.DOTALL)
    try:
        return json.loads(m.group(0) if m else s)
    except Exception:
        return {}


# Question/doc-type filler stripped from a subject before matching, so "the Highlight-to-issue spec"
# matches a doc titled "Highlight-to-issue: …" (the trailing "spec" must not break the match).
_STOPWORDS = {"the", "a", "an", "of", "for", "to", "and", "or", "in", "on", "this", "that", "it",
              "does", "do", "exist", "exists", "why", "what", "which", "how", "spec", "specification",
              "document", "doc", "docs", "page", "feature", "requirement", "thing", "our", "we", "is"}

# Tie-break rank when candidates match the same number of subject tokens — prefer the higher-level node.
_KIND_RANK = {"Doc": 3, "Section": 2, "Issue": 1, "AC": 0}


def _subject_tokens(subject: str) -> list:
    toks = [t for t in re.split(r"[^a-z0-9]+", (subject or "").lower()) if len(t) >= 3 and t not in _STOPWORDS]
    return toks or [t for t in re.split(r"[^a-z0-9]+", (subject or "").lower()) if t]


def _best(rows, toks, kind, label_fn):
    """Score candidate rows by how many subject tokens appear in the label; tie-break to the shortest
    (most specific) label. Returns (score, cand-dict) or None."""
    best = None
    for row in rows:
        label = label_fn(row)
        low = (label or "").lower()
        score = sum(1 for t in toks if t in low)
        if score <= 0:
            continue
        key = (score, -len(label or ""))
        if best is None or key > best[0]:
            best = (key, {"uuid": str(row[0]), "label": label, "kind": kind})
    return best


def _resolve_subject(db, repository, subject: str) -> Optional[dict]:
    """Map a free-text subject → a graph node: {uuid, label, kind}. Resolved against Atlas Postgres
    (authoritative for labels), workspace/repo-scoped. Token-overlap scored (not a single literal
    ILIKE) so partial/rephrased subjects still resolve; prefers the candidate matching the most subject
    words, then the shortest label. Returns None when nothing plausibly matches."""
    subj = (subject or "").strip()
    if not subj:
        return None
    ws = str(repository.workspace_id)
    rid = str(repository.id)

    m = re.search(r"#(\d{1,7})\b", subj) or re.fullmatch(r"\s*(\d{1,7})\s*", subj)   # "#42" / bare "42"
    if m:
        row = db.execute(text("select id, title, number from issues where repository_id = :r and number = :n"),
                         {"r": rid, "n": int(m.group(1))}).fetchone()
        if row:
            return {"uuid": str(row[0]), "label": f"#{row[2]} {row[1]}", "kind": "Issue"}

    toks = _subject_tokens(subj)
    ors = " OR ".join(f"{{col}} ILIKE :t{i}" for i in range(len(toks)))
    params = {f"t{i}": f"%{t}%" for i, t in enumerate(toks)}

    candidates = []
    docs = db.execute(text(
        f"select id, title from documents where workspace_id = :ws and ({ors.format(col='title')}) limit 30"),
        {"ws": ws, **params}).fetchall()
    candidates.append(_best(docs, toks, "Doc", lambda r: r[1]))
    secs = db.execute(text(
        f"select s.id, s.title from spec_sections s join documents d on d.id = s.document_id "
        f"where d.workspace_id = :ws and ({ors.format(col='s.title')}) limit 30"),
        {"ws": ws, **params}).fetchall()
    candidates.append(_best(secs, toks, "Section", lambda r: r[1]))
    iss = db.execute(text(
        f"select id, title, number from issues where repository_id = :r and ({ors.format(col='title')}) limit 30"),
        {"r": rid, **params}).fetchall()
    candidates.append(_best(iss, toks, "Issue", lambda r: f"#{r[2]} {r[1]}"))
    acs = db.execute(text(
        f"select a.id, a.description from acceptance_criteria a join spec_sections s on s.id = a.section_id "
        f"join documents d on d.id = s.document_id where d.workspace_id = :ws "
        f"and ({ors.format(col='a.description')}) limit 30"), {"ws": ws, **params}).fetchall()
    candidates.append(_best(acs, toks, "AC", lambda r: (r[1] or "")[:120]))

    scored = [c for c in candidates if c]
    if not scored:
        return None
    # Rank across kinds: most tokens matched, then higher-level node (a "spec" question should land on
    # the Doc, not one of its sections, when they tie), then shortest (most specific) label.
    scored.sort(key=lambda c: (c[0][0], _KIND_RANK.get(c[1]["kind"], 0), c[0][1]), reverse=True)
    return scored[0][1]


def answer(db, question: str, repository, *, creds) -> dict:
    """Full pipeline: route → resolve subject → traverse graph-svc → synthesize. Returns
    {answer, intent, subject?, graph, citations} or {answer, error}. Never raises."""
    from ..services.llm import call_llm

    question = (question or "").strip()
    if not question:
        return {"answer": "Ask a question about your project's graph.", "error": "empty question"}
    if not settings.GRAPH_SVC_URL:
        return {"answer": "The knowledge graph isn't configured for this deployment yet.",
                "error": "graph not configured"}
    if not getattr(creds, "api_key", None):
        return {"answer": "Graph Q&A isn't configured for this workspace yet — set an API key in "
                          "workspace settings.", "error": "no api key"}

    ns = f"ws_{repository.workspace_id}"
    ws_slug = getattr(getattr(repository, "workspace", None), "slug", None)

    routed = _extract_json(call_llm(_ROUTER_SYSTEM, f"Question: {question}", model=creds.model,
                                    api_key=creds.api_key, stage="graph-qa", workspace_slug=ws_slug))
    intent = (routed.get("intent") or "").strip().lower()
    subject = (routed.get("subject") or "").strip()
    if intent not in _VALID_INTENTS:
        return {"answer": "I can answer questions about impact ('if we remove X, what's affected?'), "
                          "provenance ('why does X exist?'), coverage gaps, or hotspots. Try rephrasing "
                          "toward one of those.", "intent": intent or "unknown", "citations": []}

    node = None
    try:
        if intent in ("impact", "provenance"):
            node = _resolve_subject(db, repository, subject)
            if not node:
                return {"answer": f"I couldn't find “{subject or question}” in this project's graph. "
                                  "Try naming a specific document, section, issue (#number), or acceptance "
                                  "criterion.", "intent": intent, "subject": subject, "citations": []}
            nid = f"{ns}:{node['uuid']}"
            path = "/impact" if intent == "impact" else "/provenance"
            graph = semantica_ingest.graph_get(path, {"namespace": ns, "node_id": nid})
        elif intent == "coverage":
            graph = semantica_ingest.graph_get("/coverage", {"namespace": ns})
        else:  # hotspots
            graph = semantica_ingest.graph_get("/hotspots", {"namespace": ns, "top_n": 10})
    except Exception as exc:  # graph-svc unreachable / error — fail open
        logger.warning("graph_qa traversal failed ws=%s intent=%s: %s", repository.workspace_id, intent, exc)
        return {"answer": "The knowledge graph is temporarily unavailable — try again shortly.",
                "intent": intent, "error": str(exc)}

    subj_note = f"\nSubject: {node['label']} ({node['kind']})" if node else ""
    summary_user = (f"Question: {question}\nGraph operation: {intent}{subj_note}\n\n"
                    f"Graph result (authoritative):\n{json.dumps(graph, default=str)[:6000]}")
    nl = (call_llm(_ANSWER_SYSTEM, summary_user, model=creds.model, api_key=creds.api_key,
                   stage="graph-qa", workspace_slug=ws_slug) or "").strip()
    citations = [node["label"]] if node else ["Project graph"]
    return {"answer": nl or "The graph query ran but produced no summary.",
            "intent": intent, "subject": (node["label"] if node else None),
            "graph": graph, "citations": citations}
