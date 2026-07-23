---
name: "ROS · Finding Code"
description: "Use before implementing to locate WHERE to make a change — semantic + keyword search over the repo's indexed source, plus how to refresh a stale index."
---

## Locate before you edit
Don't guess at file paths. The repo is indexed for search — use it to find the right place.

- `search_code(query, limit=10)` — hybrid (semantic + keyword) search over indexed source.
  Returns ranked snippets with **file path + nearest symbol**. Query in plain language
  ("where are JWT tokens verified", "celery task registration") or with symbol names. Start
  broad, then narrow; raise `limit` only if the top hits miss.
- Use it to answer "where does X live?", to find call sites before a refactor, and to confirm
  a convention already exists before inventing a new one.

## If results look stale or empty
- The index may be behind the current code, or the repo was never indexed.
- `reindex_code()` rebuilds it — but it is **owner-only** and needs the GitHub App connected +
  the repo linked. If you're an agent and search comes back empty, don't try to reindex;
  `report_blocker` noting the index is missing so a human can run it.
- Unchanged files are skipped by hash, so a refresh is cheap once wired.

## Fit with the loop
Search is the first move of the *Implement* step: find the code, read it, then change it. Pair
with `assemble_context` (see `ros-assembling-context`) for design/decision background.
