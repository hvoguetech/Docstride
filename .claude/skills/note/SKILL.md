---
name: note
description: Capture a note from the current conversation — summarize the discussion and save it to atlas via the ros `create_note` MCP tool. Use when the user says "note this", "take a note", "/note", or wants to save what was just discussed.
metadata:
  tags: notes, ros, mcp, summarize
---

## When to use

The user wants to capture the discussion (or a slice of it) as a durable **note** — e.g.
"note this", "take a note", "save what we just figured out", or `/note`. Notes are a
lightweight, PERSONAL scratchpad (private to the author by default), distinct from governed
specs/documents, and are **not** fed to agent context.

## The loop

1. **Scope it.** Note the part of the conversation to capture — by default, the discussion
   since the last note (or the current topic). If the user named a narrower scope ("note the
   decision about X"), use that. If ambiguous, ask one quick question rather than guess.

2. **Summarize** the discussion into this shape (omit empty sections):

   ```
   ## Topic
   <one line>

   ## Key points
   - …

   ## Decisions
   - …

   ## Open questions
   - …

   ## Next steps
   - …
   ```

   Keep it tight and faithful — capture what was actually said/decided, not filler. This is
   your (the agent's) summary of the live conversation; no transcript or server call is needed.

3. **Persist** with the `ros` MCP `create_note` tool:
   - `body` = the markdown summary above (required).
   - `title` = a short title (optional; derive from the topic if the user didn't give one).
   - `tags` = comma-separated, if any are obvious.
   - `issue_number` = link it if the discussion is clearly about a specific issue.
   - `share=true` only if the user asks to share it with the workspace (default: personal).
   - `owner`/`repo` resolve from the session's MCP config; pass explicitly only if needed.

4. **Confirm** back to the user: the note title/id and whether it's personal or shared. If
   `create_note` returns an `{error, ...}` (e.g. auth/repo), surface the reason and how to fix
   it (API key / owner-repo) rather than silently failing.

## Notes

- Don't over-capture: a note is a summary, not a dump. Prefer 5–15 lines.
- Reading back: `list_notes` (filter by `q`/`tag`/`issue_number`) and `get_note` retrieve notes.
- Promotion to a governed document (so it can feed agent context) is a separate, human-driven
  step — never auto-promote.
