"""The ten built-in spec-generation stages (atlas #425).

Each class is one block lifted 1:1 from the legacy ``SpecWriterEngine.execute()`` (see the
``spec_writer.py`` line references per stage) so the ``atlas-default`` pipeline is behavior-
identical. Heavy imports (models / LLM / sibling services) stay INSIDE ``run`` — the codebase's
convention — so importing this module only registers the stages and is cheap + circular-safe.

All the drafting helpers (``_compose_system``, ``_missing_sections``, ``_repair_structure``,
``_reference_context``, ``_retrieved_context``, ``_PREVIEW_MAX``) remain in ``spec_writer.py`` and
are reused here, so there is a single source of truth for the generation logic.
"""
from __future__ import annotations

import logging
import re

from app.services.spec_pipeline.context import SpecContext, StageResult
from app.services.spec_pipeline.stage import SpecStage, register

# Keep the legacy logger name so log lines are unchanged from the inline path.
logger = logging.getLogger("app.services.spec_writer")


class ResolveInputsStage(SpecStage):
    """Doc + prompt + creds + run-timeline writer, and the API-key gate. spec_writer.py:261-292."""
    key = "resolve_inputs"

    def run(self, db, ctx: SpecContext) -> StageResult:
        from app.models.document import Document
        from app.models.repository import Repository
        from app.services import ai_stage_resolver, run_lifecycle
        from app.services.coding_agent_runner import RunEventWriter

        params = ctx.run.engine_input or {}
        ctx.params = params
        doc_id = params.get("document_id")
        ctx.prompt = (params.get("prompt") or "").strip()
        ctx.mode = params.get("mode") or ""
        ctx.reference_document_ids = params.get("reference_document_ids") or []
        ctx.document = db.query(Document).filter(Document.id == doc_id).first() if doc_id else None
        if ctx.document is None:
            return StageResult(status="fail", outcome="spec_writer run has no resolvable document_id")
        if not ctx.prompt:
            return StageResult(status="fail", outcome="spec_writer run has no prompt")

        ctx.repository = (db.query(Repository)
                          .filter(Repository.id == ctx.document.repository_id).first())
        # Creds: repo-scoped when the doc belongs to a project; else the doc's WORKSPACE owner/admin
        # key so a workspace-level spec (no project) still resolves. Mirrors the legacy branch.
        if ctx.repository is not None:
            ctx.creds = ai_stage_resolver.effective_creds_for_repository(
                db, ctx.repository, "spec_writer")
        else:
            ctx.creds = ai_stage_resolver.effective_creds(
                db, ctx.document.workspace_id or ctx.run.workspace_id, "spec_writer")

        try:
            ctx.repo_id = run_lifecycle.repo_id_for_run(db, ctx.run)
        except Exception:
            ctx.repo_id = None
        ctx.events = RunEventWriter(db, ctx.run, repo_id=ctx.repo_id)
        ctx.events.record_kickoff(ctx.prompt)

        if not ctx.creds.api_key:
            msg = ("The spec writer isn't configured for this workspace yet — set an Anthropic "
                   "API key in workspace settings to enable it.")
            ctx.events.write(type="message", role="assistant", preview=msg)
            return StageResult(status="fail", outcome=msg)
        return StageResult()


class ResolveRubricStage(SpecStage):
    """Editable drafting rubric (repo → workspace → platform → code). spec_writer.py:314."""
    key = "resolve_rubric"

    def run(self, db, ctx: SpecContext) -> StageResult:
        from app.services import prompt_registry
        from app.services.spec_writer import PROMPT_KEY
        ctx.rubric = prompt_registry.resolve(db, PROMPT_KEY, ctx.repository)
        return StageResult()


class ResolveTemplateStage(SpecStage):
    """The document type's structure template sections. spec_writer.py:316-317."""
    key = "resolve_template"

    def run(self, db, ctx: SpecContext) -> StageResult:
        from app.services import document_template
        slug = getattr(getattr(ctx.document, "category", None), "slug", None)
        ctx.template_slug, ctx.template_sections = document_template.resolve_sections(
            db, slug, ctx.repository)
        return StageResult()


class ComposePromptStage(SpecStage):
    """System = rubric + structure clause + locked tail; user = idea + references + retrieved
    project context (grounding). spec_writer.py:318-339."""
    key = "compose_prompt"

    def run(self, db, ctx: SpecContext) -> StageResult:
        from app.services.spec_writer import (_compose_system, _reference_context,
                                              _retrieved_context)
        ctx.system = _compose_system(ctx.rubric.system, ctx.template_sections)
        user = (
            "Write a complete product specification in Markdown for this idea:\n\n"
            f"\"\"\"\n{ctx.prompt}\n\"\"\"\n"
        )
        if ctx.rubric.preamble:
            user = f"{ctx.rubric.preamble}\n\n{user}"
        _refs = _reference_context(db, ctx.params.get("reference_document_ids"))
        if _refs:
            user = f"{_refs}\n\n{user}"
        # Auto-retrieve relevant PROJECT context and prepend it as grounding — generate only
        # (refine already carries the full current spec). Best-effort inside _retrieved_context.
        if ctx.params.get("mode") != "refine":
            _ctx, grounding = _retrieved_context(db, ctx.repository, ctx.prompt)
            ctx.grounding = grounding
            ctx.retrieved_context = _ctx or ""   # kept for the ask_first stage (#428)
            if _ctx:
                user = f"{_ctx}\n\n{user}"
                _note = " · ".join(f"{v} {k}" for k, v in grounding.items() if v) or "none"
                ctx.events.write(type="thinking", role="assistant",
                                 preview=f"Gathered project context for grounding: {_note}.")
                try:
                    ctx.document.grounding = grounding  # "Grounded on …" chip (#401 parity)
                except Exception:  # pragma: no cover - column absent pre-migration
                    pass
        # Interleave mode (#428): steer the writer to place each AC immediately after the FR it
        # verifies (same subsection), not in a separate section. Config from the pipeline entry.
        if ctx.stage_config.get("interleave_acs"):
            ctx.system += (
                "\n\nIMPORTANT — INTERLEAVE acceptance criteria: write each functional requirement "
                "and then, IMMEDIATELY BELOW IT, its acceptance criteria — do NOT collect them in a "
                "separate Acceptance Criteria section. Keep the exact "
                "`**AC-N** (verifies FR-M): Given … When … Then …` form.")
        ctx.user = user
        return StageResult()


class GenerateStage(SpecStage):
    """Stream the draft; persist a thinking row; fail on empty. spec_writer.py:297-350.

    Reads (but in P1 ignores) ``ctx.stage_config['interleave_acs']`` — plumbed for #428.
    """
    key = "generate"

    def run(self, db, ctx: SpecContext) -> StageResult:
        from app.services import run_stream
        from app.services.llm import stream_llm
        from app.services.spec_writer import _PREVIEW_MAX

        def on_delta(kind: str, text: str) -> None:
            (ctx.thinking_buf if kind == "thinking" else ctx.text_buf).append(text)
            try:
                run_stream.publish(
                    str(ctx.run.id),
                    {"type": f"{kind}_delta", "run_id": str(ctx.run.id), "text": text},
                    repo_id=ctx.repo_id,
                )
            except Exception:  # streaming is best-effort; the persisted rows are the record
                pass

        # ask_first (#428) may have already produced a skeleton draft; only stream a full draft when
        # none exists yet (mirrors the legacy `if draft is None: draft = stream_llm(...)`).
        if not ctx.draft:
            draft = None
            # Agentic SDK path (atlas #479): ground the draft in a Freestyle VM (repo Read/Grep/Glob
            # + atlas MCP) instead of a blind single-shot. Gated by SPEC_WRITER_SDK_ENABLED; falls
            # back to stream_llm on any failure. This is THE place grounding enters the pipeline —
            # SPEC_PIPELINE_ENABLED runs the pipeline, so the flag only takes effect here, not in
            # SpecWriterEngine's legacy body.
            from app.services import spec_writer_sdk
            # Ground across every repo in scope — the doc's OWNING project + any attached scan repos
            # (atlas #501/#502), so a project-less spec (or a project spec with extra repos) grounds.
            sources = spec_writer_sdk.resolve_scan_sources(db, ctx.document, ctx.repository)
            if spec_writer_sdk.is_enabled() and sources:
                from app.services.spec_writer import _sdk_draft
                draft = _sdk_draft(db, ctx.repository, ctx.document, user_prompt=ctx.user,
                                   model=ctx.model(), api_key=ctx.creds.api_key,
                                   on_delta=on_delta, writer=ctx.events, sources=sources)
            if draft is None:
                draft = stream_llm(ctx.system, ctx.user, model=ctx.model(),
                                   api_key=ctx.creds.api_key, on_delta=on_delta)
            thinking = "".join(ctx.thinking_buf).strip()
            if thinking:
                ctx.events.write(type="thinking", role="assistant", preview=thinking[:_PREVIEW_MAX])
            ctx.draft = (draft or "".join(ctx.text_buf)).strip()

        if not ctx.draft:
            return StageResult(status="fail", outcome="the spec writer returned no content")
        return StageResult()


class LintRepairStage(SpecStage):
    """Structure linter + auto-repair for missing REQUIRED sections (#372). spec_writer.py:356-369."""
    key = "lint_repair"

    def run(self, db, ctx: SpecContext) -> StageResult:
        from app.services.spec_writer import (_missing_sections, _repair_structure,
                                              _section_title)
        missing = _missing_sections(ctx.draft, ctx.template_sections)
        if missing:
            names = ", ".join(_section_title(m) for m in missing)
            ctx.events.write(type="thinking", role="assistant",
                             preview=f"Structure check — adding missing section(s): {names}")
            try:
                repaired = _repair_structure(
                    ctx.draft, missing, ctx.system, model=ctx.model(), api_key=ctx.creds.api_key)
                if (repaired and len(repaired) >= 0.6 * len(ctx.draft)
                        and len(_missing_sections(repaired, ctx.template_sections)) < len(missing)):
                    ctx.draft = repaired.strip()
            except Exception:  # pragma: no cover - repair is best-effort
                logger.debug("structure auto-repair skipped", exc_info=True)
        return StageResult()


class ExtractQuestionsStage(SpecStage):
    """Parse "Open questions" out of the draft; strip that section from the persisted body.
    spec_writer.py:374-375."""
    key = "extract_questions"

    def run(self, db, ctx: SpecContext) -> StageResult:
        from app.services import spec_questions
        ctx.open_questions = spec_questions.parse_open_questions(ctx.draft)
        ctx.body = (spec_questions.strip_open_questions(ctx.draft)
                    if ctx.open_questions else ctx.draft)
        return StageResult()


class PersistStage(SpecStage):
    """Write the body as a new DocumentRevision + reindex retrieval chunks. spec_writer.py:378-394."""
    key = "persist"

    def run(self, db, ctx: SpecContext) -> StageResult:
        from sqlalchemy import func
        from app.models.document import DocumentRevision
        from app.services import chunking

        max_rev = (db.query(func.max(DocumentRevision.revision_number))
                   .filter(DocumentRevision.document_id == ctx.document.id).scalar() or 0)
        revision = DocumentRevision(
            document_id=ctx.document.id, revision_number=max_rev + 1,
            editor_id=ctx.run.agent_user_id or ctx.document.author_id, title=ctx.document.title,
            content_json={"type": "doc", "format": "markdown", "source": ctx.body},
            content_html="", content_text=ctx.body, summary="Drafted by the spec writer",
        )
        db.add(revision)
        db.flush()
        ctx.document.current_revision_id = revision.id
        ctx.revision = revision
        try:
            chunking.reindex_document(db, ctx.document)
        except Exception:  # pragma: no cover - reindex is best-effort
            logger.debug("reindex after spec draft skipped", exc_info=True)
        return StageResult()


class StructureStage(SpecStage):
    """Decompose the body into SpecSection + draft AcceptanceCriterion rows (LLM extract, else the
    deterministic parser). spec_writer.py:403-416."""
    key = "structure"

    def run(self, db, ctx: SpecContext) -> StageResult:
        try:
            from app.services import prompt_registry, spec_body_parse, spec_extraction
            if ctx.stage_config.get("nested"):
                # Nested (#428/#410): deterministic tree parse so each FR's ACs persist as
                # per-subsection rows (parent_id/level). Skips the flat LLM extract.
                parsed = spec_body_parse.parse_body_to_tree(ctx.document.title, ctx.body)
            else:
                resolved = prompt_registry.resolve(db, spec_extraction.PROMPT_KEY, ctx.repository)
                parsed = spec_extraction.extract_from_text(
                    ctx.document.title, ctx.body, model=ctx.creds.model, api_key=ctx.creds.api_key,
                    system=resolved.system, preamble=resolved.preamble,
                )
                if not (parsed and parsed.get("sections")):
                    parsed = spec_body_parse.parse_body_to_structure(ctx.document.title, ctx.body)
            if parsed and parsed.get("sections"):
                ctx.structure_summary = spec_extraction.persist_extraction(db, ctx.document, parsed)
                logger.info("spec_writer structured %s: %s", ctx.document.id, ctx.structure_summary)
        except Exception:  # pragma: no cover - structuring is best-effort
            logger.debug("spec section extraction after draft skipped", exc_info=True)
        return StageResult()


class FinalizeStage(SpecStage):
    """Capture open questions, write the final message row, set the run outcome + detail.
    spec_writer.py:418-429."""
    key = "finalize"

    def run(self, db, ctx: SpecContext) -> StageResult:
        from app.services import spec_questions
        from app.services.spec_writer import _PREVIEW_MAX
        try:
            ctx.new_questions = spec_questions.capture(
                db, ctx.document, ctx.open_questions, "spec_writer")
        except Exception:  # pragma: no cover - capture is best-effort
            logger.debug("open-question capture skipped", exc_info=True)

        ctx.events.write(type="message", role="assistant", preview=ctx.body[:_PREVIEW_MAX])
        ctx.outcome = f"Drafted “{ctx.document.title}” ({len(ctx.draft)} chars)."
        ctx.detail = {
            "document_id": str(ctx.document.id),
            "open_questions": ctx.new_questions,
            "grounding": ctx.grounding,
        }
        return StageResult(detail=ctx.detail)


class AskFirstStage(SpecStage):
    """Pre-draft ask-first gate (#401 behavior, staged in #428). If the idea + retrieved context is
    too thin to draft confidently, produce a SKELETON (idea + section stubs + blocking questions)
    into ``ctx.draft`` instead of guessing — the generate stage then skips streaming. Gated to
    generate-mode + ``SPEC_ASK_FIRST_ENABLED`` (and an optional stage ``enabled`` config). Reuses
    ``spec_writer._sufficiency_check`` / ``_skeleton`` so there is a single implementation.

    In ``atlas-default`` this keeps parity with the current legacy ``execute()`` body; best-effort
    throughout — a classifier hiccup falls through to a normal full draft."""
    key = "ask_first"

    def run(self, db, ctx: SpecContext) -> StageResult:
        from app.core.config import settings
        from app.services.spec_writer import _skeleton, _sufficiency_check
        # Honor skip_ask_first (parity with the legacy path, spec_writer.py:569): a promoted chat is
        # the source material — always draft a full spec, never gate it into a blank skeleton. Without
        # this, /spec-from-chat on a thin conversation produced a stub instead of a drafted spec.
        if ctx.params.get("mode") == "refine" or ctx.params.get("skip_ask_first") \
                or not ctx.stage_config.get("enabled", True) \
                or not getattr(settings, "SPEC_ASK_FIRST_ENABLED", True):
            return StageResult(status="skip")
        try:
            suff = _sufficiency_check(ctx.prompt, ctx.retrieved_context, ctx.template_sections,
                                      model=ctx.model(), api_key=ctx.creds.api_key)
        except Exception:  # pragma: no cover - a classifier hiccup must never block drafting
            logger.debug("ask_first sufficiency check skipped", exc_info=True)
            return StageResult(status="skip")
        if not suff.get("sufficient", True):
            questions = suff.get("questions") or []
            ctx.draft = _skeleton(ctx.document.title, ctx.prompt, ctx.template_sections, questions)
            ctx.events.write(type="thinking", role="assistant",
                             preview="Not enough detail to draft confidently — asking first: "
                                     + "; ".join(q[:80] for q in questions[:3]))
        return StageResult()


# Acceptance-criteria coverage — a functional requirement is "covered" when some AC names it.
_FR_DEF = re.compile(r"\*\*(FR-\d+)\*\*", re.IGNORECASE)
_FR_VERIFIES = re.compile(r"verifies\s+(FR-\d+)", re.IGNORECASE)


def _ac_coverage(body_md: str) -> dict:
    """Which functional requirements in the body have ≥1 acceptance criterion naming them. Returns
    ``{frs, covered, uncovered}`` (order-preserving). Pure — no DB/LLM."""
    frs = list(dict.fromkeys(m.upper() for m in _FR_DEF.findall(body_md or "")))
    covered = {m.upper() for m in _FR_VERIFIES.findall(body_md or "")}
    return {"frs": frs, "covered": sorted(covered), "uncovered": [fr for fr in frs if fr not in covered]}


class AcCriticStage(SpecStage):
    """Global acceptance-criteria pass (#428): after structuring, check that every functional
    requirement has an AC and that requirements read measurably (EARS). Records findings on the run;
    when ``config.repair`` is set, re-prompts ONCE to write ACs for the uncovered requirements and
    re-structures (idempotent). Fully best-effort — never fails the draft."""
    key = "ac_critic"

    def run(self, db, ctx: SpecContext) -> StageResult:
        try:
            from app.services import ears
            cov = _ac_coverage(ctx.body)
            try:
                ears_find = ears.findings_for_document(db, ctx.document)
            except Exception:  # pragma: no cover
                ears_find = {"violations": 0}
            findings = {"uncovered_frs": cov["uncovered"],
                        "ears_violations": int(ears_find.get("violations", 0) or 0)}
            ctx.detail["ac_critic"] = findings
            if cov["uncovered"]:
                ctx.events.write(
                    type="thinking", role="assistant",
                    preview=(f"AC critic: {len(cov['uncovered'])} requirement(s) without an "
                             f"acceptance criterion: {', '.join(cov['uncovered'][:5])}"))
                if ctx.stage_config.get("repair"):
                    self._repair(db, ctx, cov["uncovered"])
            return StageResult(detail={"ac_critic": findings})
        except Exception:  # pragma: no cover - the critic must never fail the draft
            logger.debug("ac_critic skipped", exc_info=True)
            return StageResult()

    def _repair(self, db, ctx: SpecContext, uncovered: list) -> None:
        from app.services import spec_body_parse, spec_extraction
        from app.services.llm import call_llm
        user = (
            "The specification below has requirements with NO acceptance criterion. Write ONE testable "
            f"acceptance criterion for each of: {', '.join(uncovered)}. Use EXACTLY the form "
            "`**AC-N** (verifies FR-M): Given … When … Then …`, continuing the existing AC numbering. "
            "Output ONLY the new AC lines, one per line — no prose, no headings.\n\n"
            f"Specification:\n\"\"\"\n{ctx.body}\n\"\"\""
        )
        new_acs = (call_llm("You write precise, testable Given/When/Then acceptance criteria.",
                            user, model=ctx.model(), api_key=ctx.creds.api_key) or "").strip()
        if not new_acs:
            return
        ctx.body = f"{ctx.body.rstrip()}\n\n{new_acs}\n"
        if ctx.revision is not None:      # keep the persisted revision in sync
            ctx.revision.content_text = ctx.body
            ctx.revision.content_json = {"type": "doc", "format": "markdown", "source": ctx.body}
            db.flush()
        parsed = (spec_body_parse.parse_body_to_tree(ctx.document.title, ctx.body)
                  if ctx.stage_config.get("nested")
                  else spec_body_parse.parse_body_to_structure(ctx.document.title, ctx.body))
        if parsed and parsed.get("sections"):
            spec_extraction.persist_extraction(db, ctx.document, parsed)  # idempotent — adds new ACs


# Self-register the built-ins (import-time; cheap — no heavy deps at module scope).
for _stage in (
    ResolveInputsStage(), ResolveRubricStage(), ResolveTemplateStage(), ComposePromptStage(),
    AskFirstStage(), GenerateStage(), LintRepairStage(), ExtractQuestionsStage(), PersistStage(),
    StructureStage(), AcCriticStage(), FinalizeStage(),
):
    register(_stage)
