"""SpecWriterEngine — draft a brand-new spec from a free-text prompt, streamed (atlas #259).

Realizes the dashboard "generate a spec" intent. Given an idea, it streams the model's reasoning
+ the drafted spec into the run's SSE timeline (via ``llm.stream_llm``) and writes the result as
the target document's content. Unlike ``SpecAgentEngine`` (propose-only edits to an existing
spec), this fills the *initial* content of a freshly-created empty doc — drafting, which the
accountability model lets an agent do; a human still reviews/edits and gates everything
downstream (readiness, ACs, planning).

Registered on the RunEngine port under the ``spec_writer`` runtime (matches the ``spec_writer``
built-in agent). It lives in its own module and self-registers via ``run_engine.register`` so it
does not have to be edited into ``run_engine.py``; both the API process (through the spec_studio
router import) and the Celery worker (through ``tasks.agent_tasks``) import it, so the engine is
registered wherever a run resolves.
"""

from __future__ import annotations

import logging
import re

from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun
from . import run_engine, glossary_grounding

logger = logging.getLogger(__name__)

# Inline preview cap for the persisted thinking / draft rows (mirrors coding_agent_runner).
_PREVIEW_MAX = 2000

# The LOCKED structural contract, always appended to the (editable) rubric in code. It pins the
# format that downstream code depends on — the stable ID conventions (G-N/NG-N/FR-N/NFR-N/AC-N),
# the `**AC-1** (verifies FR-1): …` line shape the spec_extraction/spec_body_parse structuring reads
# (atlas #366), and the Open-questions format spec_questions parses — so a workspace/repo rubric
# override can tune the voice without breaking structuring or open-question capture.
_STRUCTURAL_TAIL = (
    "Begin with a title (H1) and a one-paragraph Summary. In every tracked section write each item as "
    "its OWN Markdown bullet on its OWN line, in the exact form `- **<ID>**: <text>` — the identifier "
    "ALWAYS bold (`**FR-1**`), NEVER bare (`FR-1:`) and NEVER a plain unlabeled bullet — so items are "
    "easy to track and cross-reference: Goals G-1, G-2, …; Non-goals NG-1, NG-2, …; functional "
    "requirements FR-1, FR-2, …; non-functional requirements NFR-1, NFR-2, …; and acceptance criteria "
    "AC-1, AC-2, … where each AC names the requirement it verifies, e.g. "
    "`- **AC-1** (verifies FR-1): Given … When … Then …`. CRITICAL — EXACTLY ONE item per line: start a "
    "NEW `- ` bullet line before EVERY identifier; NEVER put two items on one line and NEVER run "
    "several together inside a paragraph. For example, do NOT write `FR-1: … FR-2: … FR-3: …` as a "
    "paragraph — write three separate lines `- **FR-1**: …`, `- **FR-2**: …`, `- **FR-3**: …`. In the 'Open questions' "
    "section, write ONE question per bullet, and — since the reader answers by clicking — append "
    "2–4 suggested answers in square brackets, pipe-separated, e.g. "
    "`- Platform: web app, desktop, or API? [web app | desktop | API]`; phrase the question "
    "'select all that apply' when several answers can apply, and omit the brackets only when a "
    "question is genuinely open-ended (free text). Do NOT invent facts to fill a section: when the "
    "idea doesn't give what a REQUIRED section needs (scope, a requirement, an acceptance criterion), "
    "keep that section minimal instead of guessing and raise a SPECIFIC clarifying question for the "
    "missing decision in 'Open questions' — prefer asking over assuming. Output ONLY the Markdown "
    "spec — no preamble, no code fence around the whole document."
)

# Registry key for the editable rubric (overridable per repo/workspace in the Prompts UI, with
# append-only version history). The resolved rubric is composed with the locked tail below.
PROMPT_KEY = "spec.writer"


# The ordered section list — parameterized by the document type's structure template (atlas #372)
# when available, else a generic default. Kept SEPARATE from the locked tail (ID conventions +
# output contract) so a per-type structure can never drop the traceability/format rules.
_DEFAULT_STRUCTURE_CLAUSE = (
    "Structure the document, in order: Goals / Non-goals, a Requirements section (functional + "
    "non-functional), and Acceptance Criteria."
)


def _structure_clause(sections=None) -> str:
    if not sections:
        return _DEFAULT_STRUCTURE_CLAUSE
    listed = "; ".join(
        (f'{s["title"]} — {s["hint"]}' if s.get("hint") else s["title"]) for s in sections
    )
    return (f"Structure the document with these sections, in this order: {listed}. "
            "Include a section for each.")


def _compose_system(rubric: str, sections=None) -> str:
    """Editable rubric (voice) + the per-type structure clause + the LOCKED structural contract
    (ID conventions, open-question format, output rules) → the full system prompt."""
    return f"{(rubric or '').strip()}\n\n{_structure_clause(sections)}\n\n{_STRUCTURAL_TAIL}"


# ── Structure linter + auto-repair (atlas #372) ──────────────────────────────────
# Template-driven generation steers the writer to the document type's sections, but nothing forces
# the draft to actually contain them. The linter checks the produced Markdown against the required
# sections; auto-repair re-prompts the writer to add any that are missing before we persist — so a
# generated doc conforms to its type instead of merely being asked to.

_STOP = {"and", "or", "the", "a", "an", "of", "to", "for", "in"}


def _section_title(s) -> str:
    return (s.get("title") if isinstance(s, dict) else getattr(s, "title", "")) or ""


def _section_required(s) -> bool:
    """Whether a template section GATES presence. Optional sections (``required: false`` in the
    template — e.g. a product-spec's Risks/Rollout) are never 'missing'; absence is fine. Defaults to
    required when the flag is absent."""
    v = s.get("required", True) if isinstance(s, dict) else getattr(s, "required", True)
    return True if v is None else bool(v)


def _norm_tokens(s: str) -> set:
    return {t for t in re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).split() if t and t not in _STOP}


def _missing_sections(draft: str, sections) -> list:
    """REQUIRED template sections not covered by any heading in the draft. Optional sections don't
    gate. A section counts as present when its significant title tokens are a subset of some heading's
    tokens — so 'Requirements' matches a 'Functional Requirements' heading, and 'Goals / Non-goals'
    matches a 'Non-goals' heading."""
    if not sections:
        return []
    heads = [_norm_tokens(m.group(1)) for m in re.finditer(r"(?m)^#{1,6}\s+(.+?)\s*$", draft or "")]
    missing = []
    for s in sections:
        if not _section_required(s):
            continue  # optional sections are never 'missing'
        want = _norm_tokens(_section_title(s))
        if not want:
            continue
        if not any(want <= h for h in heads):
            missing.append(s)
    return missing


def _repair_structure(draft: str, missing, system: str, *, model, api_key) -> str:
    """Re-prompt the writer to ADD the missing sections, preserving everything else + all stable IDs.
    Reuses the same (structure-aware) system prompt so the output contract still holds."""
    from .llm import call_llm
    names = ", ".join(_section_title(m) for m in missing)
    user = (
        f"The Markdown document below is MISSING these required sections for its document type: {names}. "
        "Return the COMPLETE document with those section(s) added in a sensible position, PRESERVING "
        "all existing content, headings, wording, and every stable identifier (G-N, NG-N, FR-N, "
        "NFR-N, AC-N) EXACTLY — add only what's missing. If a section genuinely doesn't apply, still "
        "include it with a brief 'None'. Output ONLY the Markdown document.\n\n"
        f"Current document:\n\"\"\"\n{draft}\n\"\"\""
    )
    return call_llm(system, user, model=model, api_key=api_key) or ""


def _reference_context(db, ref_ids, *, per_doc: int = 4000, max_docs: int = 6) -> str:
    """Format the user-attached reference documents (title + current content) into a context block
    prepended to the writer prompt. Bounded per doc + in count so the prompt stays reasonable."""
    from ..models.document import Document, DocumentRevision
    parts: list[str] = []
    for rid in (ref_ids or [])[:max_docs]:
        doc = db.query(Document).filter(Document.id == rid).first()
        if doc is None:
            continue
        rev = (
            db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
            if doc.current_revision_id else None
        )
        text = ((rev.content_text if rev else "") or "").strip()
        if not text:
            continue
        parts.append(f"### {doc.title}\n{text[:per_doc]}")
    if not parts:
        return ""
    return (
        "The user attached these existing documents as references. Treat them as authoritative "
        "context — align with them, reuse their terminology and decisions, and cite by title where "
        "relevant; do NOT copy them verbatim:\n\n" + "\n\n".join(parts)
    )


def _graph_grounding(db, repository, spec_docs: list[tuple], *, max_specs: int = 4) -> tuple[str, int]:
    """Graph-aware grounding (atlas #647) — the knowledge graph's complement to RAG. RAG retrieves
    *similar prose*; the graph knows *meaning and consequence*. Two fail-open halves:

      (a) Established terminology — the workspace's AUTHORED, canonical glossary definitions
          (``term_definitions``). Telling the writer to reuse exact terms (not coin synonyms) is what
          keeps a growing PRD corpus vocabulary-coherent — the thing embeddings can't enforce.
      (b) Collision map — for the specs RAG already surfaced, the graph blast radius (``/impact``): which
          are LOAD-BEARING (many downstream dependents) so the draft extends/references them rather than
          silently contradicting or duplicating. This is the signal RAG structurally cannot produce.

    Returns ``(block, term_count)``; ``('', 0)`` when neither half has anything (or no workspace)."""
    ws_id = getattr(repository, "workspace_id", None)
    if repository is None or not ws_id:
        return "", 0
    parts: list[str] = []
    term_count = 0

    # (a) Canonical terminology — the authored glossary — now via the shared, workspace-configurable
    # grounding helper (atlas #687). Injected in execute() directly so it also covers repo-less specs;
    # the collision map (b) stays here since it needs the RAG-retrieved spec set.

    # (b) Collision map — blast radius of the RAG-retrieved specs (graph-svc; per-call fail-open).
    try:
        from ..core.config import settings
        from . import semantica_ingest
        if settings.GRAPH_SVC_URL and spec_docs:
            ns = f"ws_{ws_id}"
            rows: list[str] = []
            for did, title in spec_docs[:max_specs]:
                try:
                    r = semantica_ingest.graph_get(
                        "/impact", {"namespace": ns, "node_id": f"{ns}:{did}", "max_depth": 4})
                except Exception:
                    continue
                total = int(r.get("impacted_total") or 0)
                if total <= 0:
                    continue
                by_type = r.get("by_type") or {}
                top = ", ".join(f"{n} {t.lower()}" for t, n in
                                sorted(by_type.items(), key=lambda kv: -kv[1])[:3])
                rows.append(f"- **{title}** — {total} downstream item(s) depend on it"
                            f"{(' (' + top + ')') if top else ''}.")
            if rows:
                parts.append(
                    "Where this spec may overlap existing work — these related specs are load-bearing "
                    "(things already depend on them). Extend or reference them; do NOT silently "
                    "contradict or duplicate them:\n" + "\n".join(rows))
    except Exception:  # pragma: no cover
        logger.debug("graph grounding: impact failed", exc_info=True)

    if not parts:
        return "", 0
    return "\n\n".join(parts), term_count


def _retrieved_context(db, repository, query: str, *, doc_budget: int = 3000, code_limit: int = 6,
                       issue_limit: int = 5) -> tuple[str, dict]:
    """Auto-assemble a BOUNDED slice of the project's context relevant to the prompt — the single
    biggest spec-quality lever (context supply chain). Composes three retrievers, each independently
    guarded so retrieval never breaks drafting:
      • similar specs & decisions — budgeted, ranked docs (``context_assembly.assemble``)
      • relevant existing code    — hybrid FTS + pgvector (``code_index.search``)
      • related issues            — lightweight term match on title/body
    Returns ``(context_block, grounding_counts)`` where counts = {specs, code, issues}; ``('', {})``
    when there's nothing (or no project)."""
    if repository is None:
        return "", {}
    parts: list[str] = []
    grounding = {"specs": 0, "code": 0, "issues": 0}
    spec_docs: list[tuple] = []   # (document_id, title) of the retrieved specs — fed to graph grounding

    # 1. Similar specs & decisions (repo + workspace-scoped docs, ranked + budgeted).
    try:
        from . import context_assembly
        asm = context_assembly.assemble(
            db, repository.id, workspace_id=getattr(repository, "workspace_id", None),
            query=query, budget_tokens=doc_budget)
        docs = [it for it in (asm.get("items") or []) if it.get("content") and it.get("source_document_id")]
        if docs:
            block = "\n\n".join(
                f"### {it.get('document_title') or 'Untitled'}"
                f"{(' › ' + it['heading']) if it.get('heading') else ''}\n{it['content']}"
                for it in docs[:8])
            parts.append("Related specs & decisions in this project:\n" + block)
            grounding["specs"] = len(docs)
            seen_ids: set = set()
            for it in docs:
                did = it["source_document_id"]
                if did not in seen_ids:
                    seen_ids.add(did)
                    spec_docs.append((did, it.get("document_title") or "Untitled"))
    except Exception:  # pragma: no cover - retrieval is best-effort
        logger.debug("context retrieval: docs failed", exc_info=True)

    # 2. Relevant existing code (hybrid search; never raises, but guard anyway).
    try:
        from . import code_index
        code = [c for c in code_index.search(db, query=query, repository_id=repository.id, limit=code_limit)
                if c.get("path")]
        if code:
            block = "\n\n".join(
                f"`{c['path']}`{(' · ' + c['symbol']) if c.get('symbol') else ''}\n{(c.get('snippet') or '')[:600]}"
                for c in code)
            parts.append("Relevant existing code (align the spec with it; don't restate it):\n" + block)
            grounding["code"] = len(code)
    except Exception:  # pragma: no cover
        logger.debug("context retrieval: code failed", exc_info=True)

    # 3. Related issues (existing work — term match on title/body).
    try:
        from sqlalchemy import or_
        from ..models.issue import Issue
        terms = [t for t in re.findall(r"[A-Za-z0-9]+", query or "") if len(t) > 3][:8]
        if terms:
            clauses = []
            for t in terms:
                pat = f"%{t}%"
                clauses += [Issue.title.ilike(pat), Issue.body.ilike(pat)]
            issues = (db.query(Issue)
                      .filter(Issue.repository_id == repository.id, or_(*clauses))
                      .order_by(Issue.updated_at.desc()).limit(issue_limit).all())
            if issues:
                block = "\n".join(
                    f"- #{i.number} {i.title} [{i.state.value if hasattr(i.state, 'value') else i.state}]"
                    for i in issues)
                parts.append("Related issues (existing work — align with it, don't duplicate):\n" + block)
                grounding["issues"] = len(issues)
    except Exception:  # pragma: no cover
        logger.debug("context retrieval: issues failed", exc_info=True)

    # 4. Graph-aware grounding (atlas #647): canonical workspace terminology + a collision map for the
    #    retrieved specs (blast radius from the knowledge graph). Fail-open — enriches when the graph /
    #    a glossary exist, never required.
    try:
        gblock, gterms = _graph_grounding(db, repository, spec_docs)
        if gblock:
            parts.append(gblock)
        if gterms:
            grounding["terms"] = gterms
    except Exception:  # pragma: no cover
        logger.debug("context retrieval: graph grounding failed", exc_info=True)

    if not parts:
        return "", {}
    header = ("Project context retrieved for grounding — treat as authoritative background. Align with "
              "it, reuse its terminology and prior decisions, and do NOT contradict or duplicate it; "
              "reference relevant items rather than restating them:\n\n")
    return header + "\n\n---\n\n".join(parts), grounding


# ── Pre-draft "ask-first" gate (atlas #401) ──────────────────────────────────────
# Before committing to a full draft, judge whether the idea + retrieved context is enough. If not,
# produce a SKELETON (idea as Summary + required section stubs + the blocking questions) instead of
# guessing a full spec — the human answers, and the existing answer→refine loop fills it in.


def _sufficiency_check(prompt: str, context_block: str, sections, *, model, api_key) -> dict:
    """Is the idea + retrieved context enough to draft a solid spec of this type, or are there
    BLOCKING unknowns that would force inventing core requirements/scope/AC? Returns
    ``{"sufficient": bool, "questions": [str]}``. Best-effort → sufficient=True on any failure (a
    classifier hiccup must never block drafting)."""
    from .llm import call_llm
    required = ", ".join(_section_title(s) for s in (sections or []) if _section_required(s)) or "the core sections"
    ctx = f"Retrieved project context:\n{context_block}\n\n" if context_block else ""
    user = (
        f"Idea:\n\"\"\"\n{prompt}\n\"\"\"\n\n{ctx}"
        f"A solid spec of this type needs: {required}.\n\n"
        "Is there ENOUGH here to draft a solid first version, or are there BLOCKING unknowns that "
        "would force inventing core requirements, scope, or acceptance criteria? Output JSON ONLY: "
        '{"sufficient": true} if you can draft well, otherwise '
        '{"sufficient": false, "questions": ["q1", ...]} with 2–5 SPECIFIC blocking questions '
        "(phrase each for a click-to-answer reader; add 2–4 suggested answers in square brackets, "
        "pipe-separated, where sensible)."
    )
    try:
        import json
        raw = call_llm("You are a precise spec-triage assistant. Output ONLY JSON.",
                       user, model=model, api_key=api_key) or ""
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        data = json.loads(m.group(0)) if m else {}
        if data.get("sufficient") is False:
            qs = [q.strip() for q in (data.get("questions") or []) if isinstance(q, str) and q.strip()]
            return {"sufficient": not qs, "questions": qs[:6]}  # insufficient but no questions → draft anyway
        return {"sufficient": True, "questions": []}
    except Exception:  # pragma: no cover - never block drafting on a classifier failure
        logger.debug("sufficiency check failed; proceeding to draft", exc_info=True)
        return {"sufficient": True, "questions": []}


def _skeleton(title: str, prompt: str, sections, questions) -> str:
    """A minimal draft for the ask-first path: the idea as Summary, each REQUIRED section as a stub
    awaiting input, and the blocking clarifying questions (captured by the normal Open-questions path;
    answering them drives a refine that fills the stubs in)."""
    out = [f"# {title}", "", "## Summary", (prompt or "").strip()[:600], ""]
    seen = {"summary", "open questions"}
    for s in (sections or []):
        t = _section_title(s)
        if not t or t.lower() in seen:
            continue
        seen.add(t.lower())
        out += [f"## {t}", "_To be drafted once the open questions below are answered._", ""]
    out.append("## Open questions")
    out += [f"- {q}" for q in (questions or [])]
    return "\n".join(out)


def _sdk_draft(db, repository, document, *, user_prompt, model, api_key, on_delta, writer, sources=None,
               skill_slugs=None):
    """Agentic spec draft via a Freestyle VM (atlas #479) — the SDK reads the real repo(s) (+ atlas
    MCP) to ground the spec. Returns the spec markdown, or None to fall back to the single-shot writer.
    Best-effort: never raises into the engine, and logs the fallback reason to the run timeline.

    Grounds across ALL repos in scope (atlas #501/#502): the doc's owning project + any attached scan
    repos. The first is the primary VM clone; the rest ride as ``extra_repos``. Callers may pass a
    pre-resolved ``sources`` list (from ``resolve_scan_sources``)."""
    from . import spec_writer_sdk
    try:
        if sources is None:
            sources = spec_writer_sdk.resolve_scan_sources(db, document, repository)
        if not sources:
            return None
        primary, extras = sources[0], sources[1:]
        result = spec_writer_sdk.run_spec_writer_sdk(
            db, repository, document,
            user_prompt=user_prompt,
            workspace_id=primary.get("workspace_id") or getattr(repository, "workspace_id", None)
            or getattr(document, "workspace_id", None),
            run_token="",  # TODO(#479): mint a run-scoped atlas MCP token — repo tools work without it
            anthropic_api_key=api_key,
            model=model,
            repo_url=primary["repo_url"],
            git_token=primary.get("git_token"),
            ref=primary.get("branch"),
            extra_repos=[{"repo_url": s["repo_url"], "git_token": s.get("git_token"),
                          "ref": s.get("branch"), "label": s.get("full_name")} for s in extras],
            skill_slugs=skill_slugs,   # chat-selected skills (atlas #634 P2); None = all active
        )
        if result.get("ok") and result.get("spec"):
            # Surface the agent's tool calls in the run timeline (observability + grounding proof, #479).
            summ = spec_writer_sdk.summarize_tool_calls(result.get("frames") or [])
            if summ:
                writer.write(type="thinking", role="assistant", preview=summ)
            # Replay the agent's text frames into the run timeline for parity with the stream path.
            for fr in (result.get("frames") or []):
                if isinstance(fr, dict) and fr.get("type") == "text" and fr.get("text"):
                    on_delta("text", fr["text"])
            return result["spec"]
        writer.write(type="thinking", role="assistant",
                     preview="Agentic (Freestyle) spec path unavailable — "
                             + (str(result.get("error")) or "no spec")
                             + "; using the single-shot writer.")
    except Exception as e:  # noqa: BLE001 — fall back to the proven path on any failure
        writer.write(type="thinking", role="assistant",
                     preview=f"Agentic spec path errored ({e}); using the single-shot writer.")
    return None


class SpecWriterEngine(run_engine.RunEngine):
    runtime = "spec_writer"

    def execute(self, db: Session, run: AgentRun) -> run_engine.RunOutcome:
        # Staged-pipeline path (atlas #425): when enabled, delegate to the data-driven spec pipeline
        # (same stages, reorderable/configurable per workflow). Default OFF → the inline legacy body
        # below runs byte-for-byte as before, so this is a no-op until a scope opts in.
        from ..core.config import settings
        if getattr(settings, "SPEC_PIPELINE_ENABLED", False):
            from .spec_pipeline.driver import run_pipeline
            return run_pipeline(db, run)

        from sqlalchemy import func

        from ..models.document import Document, DocumentRevision
        from ..models.repository import Repository
        from . import (chunking, document_template, prompt_registry, run_lifecycle, run_stream,
                       spec_questions, ai_stage_resolver, spec_writer_sdk)
        from .coding_agent_runner import RunEventWriter
        from .llm import stream_llm

        params = run.engine_input or {}
        doc_id = params.get("document_id")
        prompt = (params.get("prompt") or "").strip()
        document = db.query(Document).filter(Document.id == doc_id).first() if doc_id else None
        if document is None:
            return run_engine.RunOutcome(status="failed",
                                         outcome="spec_writer run has no resolvable document_id")
        if not prompt:
            return run_engine.RunOutcome(status="failed", outcome="spec_writer run has no prompt")

        repository = db.query(Repository).filter(Repository.id == document.repository_id).first()
        # Creds: repo-scoped when the doc belongs to a project; else resolve by the doc's WORKSPACE
        # so a workspace-level spec (no project — atlas #401 Phase 2) still uses the workspace
        # owner/admin key. The repo path is unchanged.
        if repository is not None:
            creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "spec_writer")
        else:
            creds = ai_stage_resolver.effective_creds(
                db, document.workspace_id or run.workspace_id, "spec_writer")

        try:
            repo_id = run_lifecycle.repo_id_for_run(db, run)
        except Exception:
            repo_id = None
        writer = RunEventWriter(db, run, repo_id=repo_id)
        writer.record_kickoff(prompt)

        if not creds.api_key:
            msg = ("The spec writer isn't configured for this workspace yet — set an Anthropic "
                   "API key in workspace settings to enable it.")
            writer.write(type="message", role="assistant", preview=msg)
            return run_engine.RunOutcome(status="failed", outcome=msg)

        # Live token stream: reasoning + answer deltas as ephemeral frames the run inspector
        # renders as the writer works (not persisted per-token — the durable timeline gets one
        # thinking row + the drafted-spec row below, which survive the /events refetch).
        thinking_buf: list[str] = []
        text_buf: list[str] = []

        def on_delta(kind: str, text: str) -> None:
            (thinking_buf if kind == "thinking" else text_buf).append(text)
            try:
                run_stream.publish(
                    str(run.id),
                    {"type": f"{kind}_delta", "run_id": str(run.id), "text": text},
                    repo_id=repo_id,
                )
            except Exception:  # streaming is best-effort; the persisted rows are the record
                pass

        # Resolve the editable drafting rubric (repo → workspace → platform → code default) and
        # compose it with the locked structural contract. Overrides are versioned per scope with
        # append-only history (see prompt_registry / the Prompts UI).
        writer_prompt = prompt_registry.resolve(db, PROMPT_KEY, repository)
        # Draft to the document type's structure template (repo → workspace → platform → code).
        _slug = getattr(getattr(document, "category", None), "slug", None)
        _slug_used, _tmpl_sections = document_template.resolve_sections(db, _slug, repository)
        system = _compose_system(writer_prompt.system, _tmpl_sections)
        # Fold in chat-SELECTED skills as guidance (atlas #634). The live single-shot writer has no
        # tools, so — unlike the VM agent — it can't auto-invoke/read skills on demand; only the picked
        # skills are injected here. (Full auto-invoke lives in the VM agent path, gated separately.)
        _ws_id = getattr(document, "workspace_id", None) or getattr(repository, "workspace_id", None)
        try:
            from . import spec_refine
            _sk = spec_refine._skills_guidance(db, _ws_id, params.get("skill_slugs"))
            if _sk:
                system = f"{system}\n\n{_sk}"
        except Exception:
            pass
        user = (
            "Write a complete product specification in Markdown for this idea:\n\n"
            f"\"\"\"\n{prompt}\n\"\"\"\n"
        )
        if writer_prompt.preamble:
            user = f"{writer_prompt.preamble}\n\n{user}"
        # Prepend any attached reference documents' content as authoritative context (atlas #302).
        _refs = _reference_context(db, params.get("reference_document_ids"))
        if _refs:
            user = f"{_refs}\n\n{user}"
        # Auto-retrieve relevant PROJECT context (similar specs, code, related issues) and prepend it
        # as grounding — the biggest spec-quality lever. Generate only (refine already carries the full
        # current spec); best-effort so retrieval never breaks drafting.
        grounding: dict = {}
        _ctx = ""
        if params.get("mode") != "refine":
            _ctx, grounding = _retrieved_context(db, repository, prompt)
            if _ctx:
                user = f"{_ctx}\n\n{user}"
                _note = " · ".join(f"{v} {k}" for k, v in grounding.items() if v) or "none"
                writer.write(type="thinking", role="assistant",
                             preview=f"Gathered project context for grounding: {_note}.")
                document.grounding = grounding  # persisted for the "Grounded on …" chip
            # Authored glossary — the workspace's canonical terminology (atlas #687). Injected here (not
            # only via _retrieved_context) so it also grounds REPO-LESS workspace specs. Relevance keys
            # off the brief + retrieved context; fail-open.
            _ws_id = getattr(repository, "workspace_id", None) or getattr(document, "workspace_id", None)
            _gloss = glossary_grounding.build_block(
                db, workspace_id=_ws_id, scope_text=f"{prompt}\n\n{_ctx}", repository=repository)
            if _gloss:
                user = f"{_gloss}\n\n{user}"

        # Pre-draft ask-first gate: if the idea is too thin to draft well, surface blocking clarifying
        # questions + a skeleton instead of guessing a full spec. Flag-gated; best-effort.
        _model = params.get("model") or run.model or creds.model
        draft = None

        # Agentic SDK path (atlas #479, gated by SPEC_WRITER_SDK_ENABLED): run the spec writer in a
        # Freestyle VM so it grounds the spec by reading the real repo (+ atlas MCP). Best-effort —
        # falls back to the single-shot stream_llm path below on any failure, so it's safe to enable.
        _sources = spec_writer_sdk.resolve_scan_sources(db, document, repository)  # project repo + attached scan repos (#501/#502)
        if spec_writer_sdk.is_enabled() and _sources:
            draft = _sdk_draft(db, repository, document, user_prompt=user, model=_model,
                               api_key=creds.api_key, on_delta=on_delta, writer=writer, sources=_sources,
                               skill_slugs=params.get("skill_slugs"))

        if (draft is None and params.get("mode") != "refine" and not params.get("skip_ask_first")
                and getattr(settings, "SPEC_ASK_FIRST_ENABLED", True)):
            suff = _sufficiency_check(prompt, _ctx, _tmpl_sections, model=_model, api_key=creds.api_key)
            if not suff["sufficient"]:
                draft = _skeleton(document.title, prompt, _tmpl_sections, suff["questions"])
                writer.write(type="thinking", role="assistant",
                             preview="Not enough detail to draft confidently — asking first: "
                                     + "; ".join(q[:80] for q in suff["questions"][:3]))
        if draft is None:
            draft = stream_llm(system, user, model=_model, api_key=creds.api_key, on_delta=on_delta,
                               stage="spec-writer")

        thinking = "".join(thinking_buf).strip()
        if thinking:
            writer.write(type="thinking", role="assistant", preview=thinking[:_PREVIEW_MAX])

        draft = (draft or "".join(text_buf)).strip()
        if not draft:
            return run_engine.RunOutcome(status="failed",
                                         outcome="the spec writer returned no content")

        # Structure linter + auto-repair (atlas #372): if the draft dropped any section this document
        # type's template requires, re-prompt the writer to add them (preserving everything else)
        # before we persist — so a generated doc conforms to its type. Best-effort: on any failure,
        # or if the repair doesn't actually reduce the gap / comes back degenerate, keep the draft.
        missing = _missing_sections(draft, _tmpl_sections)
        if missing:
            names = ", ".join(_section_title(m) for m in missing)
            writer.write(type="thinking", role="assistant",
                         preview=f"Structure check — adding missing section(s): {names}")
            try:
                repaired = _repair_structure(
                    draft, missing, system,
                    model=params.get("model") or run.model or creds.model, api_key=creds.api_key)
                if (repaired and len(repaired) >= 0.6 * len(draft)
                        and len(_missing_sections(repaired, _tmpl_sections)) < len(missing)):
                    draft = repaired.strip()
            except Exception:  # pragma: no cover - repair is best-effort
                logger.debug("structure auto-repair skipped", exc_info=True)

        # Extract the draft's "Open questions" into answerable SpecQuestion rows, and strip that
        # section out of the persisted body so the questions live in the clickable panel — not
        # duplicated as prose in the spec (atlas #263). Parse once; strip only when we found some.
        questions = spec_questions.parse_open_questions(draft)
        body = spec_questions.strip_open_questions(draft) if questions else draft
        # Drop any acceptance criteria the model re-emitted (same AC-N twice) — a full-doc rewrite
        # (generate/refine) occasionally duplicates them; keep the first of each (atlas #263).
        from . import spec_body_parse
        body = spec_body_parse.dedupe_acceptance_criteria(body)

        # Persist the body as the doc's content (new revision) — filling the initially-empty doc.
        max_rev = (db.query(func.max(DocumentRevision.revision_number))
                   .filter(DocumentRevision.document_id == document.id).scalar() or 0)
        revision = DocumentRevision(
            document_id=document.id, revision_number=max_rev + 1,
            # Launches always carry the initiating user; fall back to the doc author defensively
            # (editor_id is NOT NULL).
            editor_id=run.agent_user_id or document.author_id, title=document.title,
            content_json={"type": "doc", "format": "markdown", "source": body},
            content_html="", content_text=body, summary="Drafted by the spec writer",
        )
        db.add(revision)
        db.flush()
        if bool(params.get("stage")):
            # "Save as draft" (/spec staged — atlas pick-and-choose merge): put the drafted spec in the
            # DRAFT slot and leave the live version frozen. The KB / sections / questions catch up at
            # publish (the section-level merge), mirroring spec_refine.stage_draft_revision's contract.
            document.draft_revision_id = revision.id
            writer.write(type="message", role="assistant", preview=body[:_PREVIEW_MAX])
            return run_engine.RunOutcome(
                status="completed",
                outcome=f"Drafted “{document.title}” as a reviewable draft ({len(draft)} chars).",
                detail={"document_id": str(document.id), "staged": True},
            )
        document.current_revision_id = revision.id
        try:
            chunking.reindex_document(db, document)  # rebuild retrieval chunks for the new content
            # Embed the fresh chunks inline (atlas #263 Phase 3): the worker bypasses the endpoint's
            # background embed scheduler, so we embed here (one batched call) for hybrid retrieval.
            chunking.embed_document_chunks(db, document)
        except Exception:  # pragma: no cover - reindex/embed is best-effort
            logger.debug("reindex/embed after spec draft skipped", exc_info=True)

        # Structure the freshly-drafted body into SpecSection + draft AcceptanceCriterion rows so a
        # generated spec lands DECOMPOSED (feeds the readiness/AC gate + the doc Index) instead of as
        # one blob. spec_writer writes the revision directly and runs on the worker, so it bypasses the
        # documents-endpoint extraction hook (and its asyncio scheduler) — we structure inline on our
        # own session. Prefer the span-verified LLM extraction (we already hold a key); fall back to the
        # deterministic body parser. Best-effort: a failure here must never fail the draft. All emitted
        # ACs are drafts (not_met) and readiness is untouched — accountability holds.
        try:
            from . import prompt_registry, spec_body_parse, spec_extraction
            resolved = prompt_registry.resolve(db, spec_extraction.PROMPT_KEY, repository)
            parsed = spec_extraction.extract_from_text(
                document.title, body, model=creds.model, api_key=creds.api_key,
                system=resolved.system, preamble=resolved.preamble,
            )
            if not (parsed and parsed.get("sections")):
                parsed = spec_body_parse.parse_body_to_structure(document.title, body)
            if parsed and parsed.get("sections"):
                # SAVEPOINT: structuring is best-effort and MUST NOT be able to roll back the
                # already-flushed draft revision. Without the nested transaction, a failed INSERT
                # here poisons the session and detonates at the worker's outer commit, discarding
                # the whole draft → a blank spec. The savepoint contains any such failure.
                with db.begin_nested():
                    summary = spec_extraction.persist_extraction(db, document, parsed)
                logger.info("spec_writer structured %s: %s", document.id, summary)
        except Exception:  # pragma: no cover - structuring is best-effort
            logger.debug("spec section extraction after draft skipped", exc_info=True)

        new_qs = 0
        try:
            new_qs = spec_questions.capture(db, document, questions, "spec_writer")
        except Exception:  # pragma: no cover - capture is best-effort
            logger.debug("open-question capture skipped", exc_info=True)

        # Auto glossary-check the fresh draft (atlas #688) — flag contradictions + coined synonyms as
        # open questions. Gated by the workspace policy; best-effort.
        try:
            from . import glossary_check, glossary_authoring
            _ws_id = getattr(repository, "workspace_id", None) or getattr(document, "workspace_id", None)
            glossary_check.maybe_autocheck(db, document, _ws_id, repository=repository, content=body)
            glossary_authoring.maybe_autopropose(db, document, _ws_id, repository=repository, content=body)
        except Exception:  # pragma: no cover
            logger.debug("auto glossary check/propose after draft skipped", exc_info=True)

        writer.write(type="message", role="assistant", preview=body[:_PREVIEW_MAX])
        return run_engine.RunOutcome(
            status="completed",
            outcome=f"Drafted “{document.title}” ({len(draft)} chars).",
            detail={"document_id": str(document.id), "open_questions": new_qs, "grounding": grounding},
        )


register = run_engine.register(SpecWriterEngine())
