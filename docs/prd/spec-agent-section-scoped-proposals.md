# Spec Agent — section-scoped proposals

**Status:** proposed (backend). Frontend groundwork shipped: the Spec Agent pane is mounted beside the
doc with quick-asks (incl. "Fix missing sections", which pulls gaps from `structure-lint`). This PRD
covers making the agent edit **one section** at a time instead of rewriting the whole spec.

## Problem

Today `POST /repos/{owner}/{repo}/documents/{docId}/agent/chat` returns `proposed_content` = the
**entire** revised spec. The pane diffs the whole doc and Apply writes a full new revision. That is:

- **Risky** — a full rewrite can silently alter unrelated sections; the human has to eyeball a large diff.
- **Coarse** — it fights the type model, where a document is an ordered set of template `sections`
  (`[{key, title, hint, required}]`, atlas #372) that the structure linter already parses.
- **Weak for "fix missing sections"** — the natural fix is "add exactly section X", not "here's a new doc."

## Goal

Let the agent propose a change scoped to a **single section**, so the diff is small, the Apply is
low-risk, and it composes with the per-type structure (add/repair one required section at a time).

## Design

**1. `agent/chat` request — optional `target_section` (section key).**
When set, the agent is prompted to return **only** the revised markdown for that section (heading + body),
not the whole doc. Unset ⇒ current full-doc behavior (backward compatible).

**2. `agent/chat` response — add `proposed_section`.**
```jsonc
{ "reply": "...", "resolved_refs": [...],
  "proposed_content": null,                       // still used for full-doc asks
  "proposed_section": { "key": "data-model", "title": "Data model", "content": "## Data model\n..." } }
```
Exactly one of `proposed_content` / `proposed_section` is set.

**3. Section splice — one source of truth.**
Add `services/spec_structure.splice_section(current_md, section_key, new_md) -> str` that replaces (or
inserts, for a missing section, at the template-defined order) that section, reusing the **same section
boundary parser the structure linter/`doc_rules` already use** (atlas #372/#408) so lint and edit agree.

**4. Apply — server-side splice.**
Extend `POST …/documents/{docId}/revisions` to accept `{ section_key, section_content }`: the server
splices into the *current* revision and writes the new revision (avoids duplicating splice logic in the
frontend and races against concurrent edits). Full-doc apply (`content_text`) stays as-is.

## Frontend (incremental follow-up)

- Pass `target_section` when the ask is section-scoped (quick-ask targeting a specific missing section;
  a per-section "ask the agent to draft/fix this" affordance in the editor's structure panel).
- Render a **section-scoped diff** (just that section) + Apply.
- "Fix missing sections" iterates section-by-section (add one required section per turn) instead of a
  single large rewrite.

## Non-goals / preserved

- Accountability unchanged: **agent proposes, human Applies**, lock-gated, every Apply = a new revision.
- No change to full-doc asks; `target_section` is purely additive.

## Effort

Medium, mostly backend: chat schema (`target_section` in, `proposed_section` out) + a section-scoped
prompt branch + `splice_section` util (reuses the existing section parser) + the revisions apply path.
Frontend is incremental on the already-mounted pane.
