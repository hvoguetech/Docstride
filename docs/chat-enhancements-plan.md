# Builder chat enhancements plan

Enhancements to the Builder chat (`SessionChat` + `chat_sessions.py`) that advance the Atlas PM
objective: a **product-centric** spine, **understanding-first** intake, **agent-drafts / human-confirms**,
and turning **conversation into governed, reusable context**. The chat is the primary front door.

## Current state (verified 2026-08-23)

- The assistant is a **generic** "helpful product/software assistant" (`_ASSISTANT_SYSTEM`); it is
  **not product-grounded**. Grounding is limited to optional `reference_document_ids` (attached
  uploads) and, on the spec_edit path, the bound spec via `spec_chat.reply`.
- Replies are **single-shot** — `llm_router.complete[_with_tools]` returns one message; there is no
  token streaming to the user.
- Answers carry **no citations** — grounding is injected into the prompt but never surfaced.
- **Impact / ChangeEvent analysis is not wired into the chat** at all (no references in
  `chat_sessions.py`). SpecOps impact lives on a separate surface.
- Intent front door exists: `_route_chat` → `intent_router.classify` → spec_create / spec_edit /
  search / clarify / (file|chat). Clarify MCQs already dual-write to `Decision`.

## Enhancements (priority order)

### 3. Grounding citations on chat answers  ·  effort: LOW  ·  BUILD FIRST
**Problem:** the QA/general reply grounds on attached docs (and, when bound, the spec) but never shows
what it used — no trust signal, no way to spot a hallucinated answer.
**Design:** in `assistant_reply`, collect the grounding sources actually injected into the prompt —
(a) attached reference docs, and (b) the **bound spec** (inject its current text when `s.document_id`
is set; today the general path ignores it). Record them on the assistant message
`meta.grounding = { docs: [{id, title}] }`. Frontend renders "Grounded on" chips under the answer
(mirrors the existing count-based "Grounded on" in `builder-spec.tsx`), each linking to the doc/spec.
**Reuse:** grounding assembly already exists; only surfacing + bound-spec injection are new.
**Acceptance:** a spec-bound chat answer shows a chip for the spec; an answer over an attached upload
shows a chip per contributing doc; ungrounded chit-chat shows none. No chip is shown for a source not
actually in the prompt (honest citations).

### 2. Impact preview before a chat edit is staged  ·  effort: MEDIUM
**Problem:** a chat edit stages a draft with zero blast-radius awareness — the human confirms blind.
**Design:** on the spec_edit path, before/at staging, compute the change's impact (which ACs / spec
sections / downstream specs it touches, severity + one-line rationale each) and return it on the
staged-draft message meta. The chat card renders an "Impacts: FR-7, AC-3, 2 downstream specs" summary
above Publish/Discard; expanding opens the impact detail. Pairs with the publish-rationale capture
already shipped (see the draft-publish flow).
**Reuse:** graph `/impact` + `/coverage`, `ChangeEvent` (`models/change_event.py`, SpecOps #607/#608),
existing section-diff.
**Acceptance:** editing a spec via chat surfaces the affected objects before publish; publishing still
records the rationale; no impact call blocks/erroring the edit (fail-open).

### 4. Capture a chat turn as a Decision  ·  effort: LOW–MEDIUM
**Problem:** human calls made in chat ("let's go with B") evaporate — not governed, not reusable.
**Design:** a per-turn "Capture as decision" CTA (next to Copy/Fork/Ask) that promotes the turn to a
`Decision` (prompt = the question/turn, chosen = the call, rationale, owner), surfaced in the
workspace Governance/Decisions tab.
**Reuse:** the `Decision` primitive + the existing clarify-MCQ → Decision dual-write path.
**Acceptance:** capturing a turn creates a `decided` Decision linked to this session; it appears in
Governance; idempotent per (source, source_ref).

### 1. Product-grounded chat (Flow 2 / enhance)  ·  effort: MEDIUM–HIGH  ·  STRATEGIC DESTINATION
**Problem:** the chat binds to a spec doc at best; it can't reason over a **Product** as the source of
truth, which is the core of the product-centric thesis.
**Design:** let a chat be scoped to a Product; ground every turn on that product's Model (glossary,
decisions, personas, features, open questions), and route "change feature X" through the enhance flow
(disambiguate product → ground → `ChangeEvent` → proposed revision, human-confirmed). Builds directly
on #3 (grounding surfacing) and #2 (impact).
**Reuse:** Product entity (shipped #656–#663), Product Model assembly, graph impact/coverage,
`ChangeEvent`. See `product-centric-workflow` memory (Flow 2 = "still to build").
**Acceptance:** a product-scoped chat answers from the Product Model with citations; an enhance request
produces an impact-previewed, human-confirmed proposed revision.

## Sequencing

**#3 → #2 → #4 → #1.** #3 is the cheap trust win and lays the citation/grounding-surfacing groundwork;
#2 adds confirm-with-eyes-open; #4 captures governed context; #1 is the destination that composes them
into the product-centric enhance flow. Deferred items are tracked in memory alongside
`product-repo-attach-github-picker`.
