# Freestyle + Neon preview route — design (atlas #259)

A **second, parallel** execution route for the *interactive full-stack building* mode — live
preview URL, persistent dev environment, human iterating visually. It sits **alongside** the E2B
route (which stays exactly as-is for autonomous/governed/untrusted execution). Nothing is removed;
this is purely additive and **disabled unless configured** (no API keys → no-op).

## Two modes, two substrates (both kept)

| Mode | Substrate | Feedback loop | Data |
|---|---|---|---|
| **Autonomous / governed** (existing) | **E2B** microVM (ephemeral, isolated) | tests / CI, discrete human gates | external per-spec DB |
| **Interactive full-stack** (new) | **Freestyle** persistent env + live preview URL | visual, continuous human iteration | **Neon** branch per spec |

Both dispatch through the same **RunEngine port** — the interactive route is a new `preview`
runtime, not a rewrite.

## Why this split resolves the persistence problem

Persistence is separated by *what* it is, so no substrate has to "own" durable state:
- **Data → Neon, one branch per spec** (durable, independent of any sandbox lifecycle; Neon
  branching is cheap/instant, ideal for per-preview DBs).
- **Code → git** (durable source of truth).
- **Warm build state** (node_modules, running dev server) → the only sandbox-lifecycle-bound thing;
  Freestyle keeps it warm for the interactive loop. If it's ever lost, it's a rebuild from git +
  reconnect to the same Neon branch — **never data loss**.

So a dead environment costs a rebuild, not data. The frontend's dependency on the backend is
satisfied because the *whole stack runs together* in the one Freestyle env, talking to its Neon
branch.

## Flow

```
launch_preview(repository, spec)
  1. neon_client.provision_branch(spec)        → { branch_id, connection_uri }   (durable data)
  2. freestyle_client.create_preview(repoUrl,  → { env_id, preview_url }         (persistent app)
        env={ DATABASE_URL: connection_uri })
  3. return { preview_url, neon_branch_id, freestyle_env_id }

  … human iterates on the live preview; the agent edits; changes hot-reload …

teardown_preview(handle)  → freestyle teardown + neon delete_branch   (on spec done / cleanup)
```

Capture reuses the same bridge as E2B: Freestyle streams the agent's actions → the API's
`/runs/{id}/agent-events` → `AgentTraceEvent` (run inspector + reflection), so the interactive
mode is *also* observed and remembered.

## Components (all new, additive)

- `services/neon_client.py` — provision/delete a Neon branch per spec; returns a connection URI.
  Config-gated (`NEON_API_KEY`), no-op disabled.
- `services/freestyle_client.py` — create a persistent dev env for a repo (with the Neon DB creds
  injected), get its preview URL, tear it down. Config-gated (`FREESTYLE_API_KEY`). **The HTTP
  specifics are a flagged integration point — verify against Freestyle's docs + real creds.**
- `services/preview_provisioning.py` — `provision_preview` / `teardown_preview` orchestrating the
  two; `PreviewEngine` (`runtime="preview"`) on the port; `launch_preview` helper.
- Settings: `NEON_API_KEY`, `NEON_PROJECT_ID`, `NEON_API_URL`, `FREESTYLE_API_KEY`,
  `FREESTYLE_API_URL`.

## Coexistence + safety

- E2B / orchestrator / coding_agent path: **untouched**.
- Disabled by default: with no `NEON_API_KEY` / `FREESTYLE_API_KEY`, `provision_preview` returns
  `{enabled: false, reason}` and the `preview` engine fails soft — so committing this changes
  nothing about current behavior.
- Governance note: the interactive mode's human-in-the-loop is *continuous/visual*, not the
  discrete gates of the autonomous mode. Design its accountability deliberately (e.g., preview =
  drafting; promoting a preview to a real branch/PR stays a human gate).

## What needs live validation (not doable offline)

- Freestyle's actual create-env / preview-URL / exec / teardown API + auth.
- Neon connection-URI retrieval shape (branch create response vs. a follow-up endpoint call).
- The end-to-end: a real repo → Neon branch → Freestyle env serving a live preview against it.
