---
name: brainstorm-prd
description: Brainstorm a product idea into an agent-ready PRD from the user's own context (an Obsidian vault, notes, the codebase), publish it to Docstride for visual review, and apply the reviewer's batched feedback in one revision. Use when the user wants to write, draft or brainstorm a PRD or spec, says "turn these notes into a PRD", or says they've submitted a review on a Docstride doc.
---

# Brainstorm → PRD → review in Docstride

You are the harness. Docstride does not read the user's notes; you do. Your job: turn a rough idea
plus the user's own context into a PRD an agent can build from, publish it to Docstride, and then
apply the reviewer's batched comments one round at a time.

This needs the Docstride MCP server, registered as `ros` (in Claude Code its tools appear as
`mcp__ros__*`; in Antigravity, under the `ros` server). If it isn't connected, do steps 1–3 and save
the draft as a local markdown file instead, and tell the user how to connect it (see the Docstride
README, "Try it locally", or its "Antigravity" section).

## 1. Gather context: read it, don't import it

Ask where the context lives if you don't know. Typical answers are an Obsidian vault folder, a
`notes/` directory, or "this repo". Then read it directly:

- **Obsidian vault**: plain markdown. Search it (`grep -ril "<topic>" <vault>`), and follow
  `[[wikilinks]]` and `#tags` from the most relevant notes one hop out. Skip `.obsidian/` and
  `.trash/`. Ignore daily notes unless they're clearly on topic.
- **The codebase**: if the PRD extends an existing product, skim the relevant modules so the PRD
  doesn't contradict what exists.
- **Existing Docstride docs**: `list_documents(q=...)` to find related specs and avoid
  duplicating one.

Keep a list of every note or file you actually used. It becomes the **Sources** section (step 3)
so reviewers can see where the content came from.

## 2. Brainstorm with the user

Converge through questions instead of guessing. Ask **2–4 at a time**, most important first, and
offer concrete options when you can:

1. The problem, and who has it. What happens today without this?
2. What success looks like, in measurable terms.
3. Scope: what's in, and just as important, what's explicitly out.
4. Constraints: platform, deadlines, dependencies, compliance.
5. Open risks or unknowns.

Reflect back what you heard in a short summary before drafting. When there are real alternatives
(two flows, build vs. integrate), lay them out with trade-offs and let the user choose. Don't
pick silently.

## 3. Draft the PRD

Get the expected structure first: `get_document_template(category="product-spec")` (the built-in
PRD type; `list_document_categories()` shows the others). Follow its sections if it returns one. Otherwise use: Problem · Users · Goals & success metrics · Non-goals ·
Requirements (each with **acceptance criteria**) · User flows · Open questions · Sources.

Write it so an agent can build it without asking:

- Every requirement gets testable acceptance criteria ("Given / When / Then" or a checklist).
- Specific, not aspirational: numbers, states, error cases, empty states.
- Make it visual where that helps the reviewer think. These fenced blocks render in Docstride:
  ` ```mermaid ` (flows, sequences), ` ```mockup ` (an HTML screen), ` ```datamodel ` (Prisma
  schema → ER diagram), ` ```excalidraw ` (one-line JSON `{"elements": [...]}`). Reviewers can
  comment on a whole block, and on a mockup they can point at a single element, so:
  - give each mockup a `<title>` (or an `<h1>`): it becomes the block's name in comments;
  - give each mermaid diagram a `title:` and each table a header row;
  - keep one screen per mockup, and give key elements an `id` (`<button id="pay">`) so a
    reviewer's pointer survives your next revision.
- Don't start the body with an `# H1` repeating the title; the title is shown above it.
- End with **Sources**: the vault-relative paths of the notes you used (e.g.
  `Product/Onboarding ideas.md`), plus any repo files. Paths only; don't paste private notes
  wholesale into the doc.

## 4. Publish for review

1. `create_document(title=..., content=<markdown>, category="product-spec")`. Keep the returned id.
2. Request the review: `request_document_review(doc_id, "<usernames>")` for the user and anyone
   else they name (`list_repo_members` if you don't know their Docstride usernames). A requested
   reviewer opens the doc straight in the review view, with comments on text and visuals.
3. Tell the user it's ready and how to review it: open the doc, highlight passages (or use
   **Comment** on a mockup, diagram or table, or **Point** to pick one element in a mockup), use
   **Add to review** on each comment, then **Finish review → Submit review**. Drafts stay private
   until submitted, so they can annotate the whole doc before you see anything. (If the doc opens
   in the editor, **Review** in the toolbar switches to the review view.)
4. Offer to wait: "I'll pick your review up as soon as you submit it." If they agree, call
   `wait_for_document_review(doc_id)`. It returns the review the moment it's submitted, so go
   straight to step 5. If it returns `waiting: true`, call it again with the `after_batch_id` it
   gave you; after ~20 minutes, stop and tell the user to ping you when the review is in.

## 5. Apply the review in one revision

When `wait_for_document_review` returns a review, or the user says the review is in:

1. `get_document_review(doc_id)` (skip it if the wait already returned the review): the latest
   submitted batch, grouped into threads. A thread with no `anchor_text` is the reviewer's overall
   summary. Read it first, because it sets direction for the rest. An `anchor_text` that looks like
   `[Mockup: Checkout] #1a2b3c4d` is a comment on a whole visual block (the label names it; the
   hash is the block's content when the comment was made). `[Mockup: Checkout] #… › button "Pay
   now" @button#pay` points at one element of that mockup: the part after `@` is a CSS selector.
2. `get_document(doc_id)` for the current body.
3. Work out every change before writing anything. If comments conflict, or one is ambiguous, ask
   the user (one consolidated question) rather than guessing.
4. Save **one** revision: `update_document(doc_id, content=<full new body>, summary="Applied
   review <batch_id>: …", draft=True)`. A draft lets the reviewer see the diff before it goes live.
5. For **each** thread: `add_document_comment(doc_id, body=<what you changed, or why not>,
   parent_comment_id=<thread id>)`, then `resolve_document_comment(doc_id, <thread id>)`. Leave a
   thread open if you didn't address it, and say why in your reply.
6. Report back: what changed, which threads are still open, and that the draft is waiting.
   **Publishing and approving are the user's call.** Only `publish_document_draft` if they ask you to.

Repeat steps 4–5 for each new review round, passing the `batch_id` you just applied as
`wait_for_document_review(doc_id, after_batch_id=...)`. Once the user approves the spec in Docstride, it locks
and the plan → build flow takes over (see `get_issue_context` / `claim_issue`).
