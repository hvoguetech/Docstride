# Epic (ready-to-file) — Location-independent agent enforcement

**Status:** staged — file in `marut/atlas` when the ros MCP reconnects. Refines the assurance-wedge
epic **#572** and re-orders its P0 (#573).

## Why this epic exists (the reframe)
You cannot control an agent's **process** if it runs outside an environment you host (a dev's laptop,
Copilot on GitHub's infra, Codex in a terminal). Cooperative chokepoints — an MCP proxy or a
PreToolUse hook the agent is *configured* to use — are only as strong as the org's ability to mandate
that config; a determined or externally-hosted agent routes around them.

**Principle:** own the chokepoints the agent *cannot route around* — the **credentials it needs** and
**what it's allowed to land** — not the agent itself. Those are enforced by the target systems and the
code host, so they work no matter where the agent runs.

**Honest guarantee:** not "we intercept every action of any agent," but —
> *"The agent can only touch what it was granted (brokered, scoped creds), and nothing it produces is
> accepted without independent proof and human approval (the gate)."*

This keeps Atlas an **additive layer, not a host**, and makes vendor-neutrality real.

## Children (in priority order)

### 1. Acceptance gate + protected verification — HIGHEST (answers "agent runs outside" head-on)
A GitHub-App **required status check**: an agent (anywhere) opens a PR; the check stays **red** until
Atlas's protected verification passes AND an authorized human approves; **GitHub blocks the merge**
until then. Emits the proof-of-work card.
- **AC:** a PR from a fully external agent cannot merge until the Atlas check is green; no agent can
  self-approve; verification runs in an executor-isolated env; a proof-of-work card is produced and
  linked. Works identically for Copilot / Codex / Claude Code / human.

### 2. Credential / identity broker — location-independent access control
Atlas issues **scoped, short-lived, revocable, logged** tokens (GitHub App installation tokens scoped
to repo/paths; cloud STS; DB creds). The agent — wherever it runs — can reach a real system only via
an Atlas-brokered credential.
- **AC:** an agent cannot reach the repo / prod / DB without an Atlas-issued scoped token; scope is
  enforced by the target system; revocation + full audit work. (Overlaps Okta-for-agents; Atlas's edge
  is coupling it to requirement-level verification + acceptance.)

### 3. Sandbox execution mode — optional high-assurance (hosted)
For regulated/max-assurance work, run the agent in the Freestyle VM with Atlas-controlled creds,
egress, and filesystem. Full control — but requires hosting, so it's a *mode*, not the mechanism.
- **AC:** in hosted mode the agent cannot exceed granted scope (egress/creds/paths).

### 4. Tool-access broker / managed-env gateway — real in managed environments (already spiked)
The policy broker built in P0 (#573): allow/block/require-approval per tool call with actionable
reasons + evidence ledger, via a PreToolUse hook or an MCP proxy. Load-bearing **only** where the org
mandates the agent config or routes tools through an Atlas gateway.
- **Status:** engine + ledger + CLI/hook + MCP proxy skeleton + 13 tests DONE on the spike branch.
- **AC:** out-of-policy tool call blocked with a reason (met, in managed/mandated configs).

## Re-ordering of the wedge spike (#573)
Prioritize **#1 acceptance gate** as the next spike slice (it's the sharpest proof for externally-run
agents and produces the proof-of-work card), then **#2 credential broker**. The tool-broker (#4) and
sandbox (#3) are the managed/hosted modes, not the requirement.
