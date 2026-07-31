# Spec Writer → Full Agentic Chat on the Claude Agent SDK

**Status:** Design (decided). Tracking: atlas #476. Scaffold: `apps/api/app/services/spec_writer_sdk.py`.

**Decisions locked in:**
1. We will support a **full multi-turn chat flow** for the spec writer (Claude-Code-style), not just single-shot generation.
2. We will build it on the **Claude Agent SDK** (Python) — the SDK owns the agent loop, tools, MCP, and compaction; atlas owns memory, session state, scoping, and governance.
3. Agent execution **standardizes on Freestyle** — E2B is dropped as the agent path. The full-chat SDK runs **inside a Freestyle VM, one per active chat session** (warm-reused while alive; resumed from the durable store when gone).

This doc answers the question that gates correctness: **"if we run a full chat, is our context set correctly?"** The model is not the risk; the *seams* between a Claude-Code session and atlas's stateless, multi-tenant, ephemeral-VM architecture are. Each section below closes one seam.

---

## 1. Architecture at a glance

```
Builder chat turn ──HTTP──> API ──enqueue──> Worker
                                               │
                                               ▼
                                    ┌────────────────────────┐
                                    │  Sandbox (repo checkout) │  ← where the SDK runs
                                    │  Claude Agent SDK loop   │
                                    │   • system prompt = atlas CLAUDE.md (injected)
                                    │   • tools: repo Read/Grep/Glob (read-only)
                                    │   • MCP: atlas `ros` (read) + Linear/Jira (read-only, PAT)
                                    │   • emit_spec (in-process capture)
                                    └────────────┬───────────┘
                                                 │ stream frames + tool-call events + transcript
                                                 ▼
                              atlas DB / blob store  ← SOURCE OF TRUTH
                       (AgentRun · transcript · SpecQuestion · agent-memory doc)
```

Principle: **the sandbox is disposable; atlas is authoritative.** Nothing the agent needs to remember lives only on the VM.

---

## 2. Session model (closes seam: continuity across stateless turns)

A chat spans many HTTP requests, possibly on different workers/sandboxes. A fresh `query()` per turn would lose all prior context. Resolution:

- **One chat session ↔ one atlas `AgentRun`** (reuse `AgentRun.session_id`, `runtime="spec_chat"`). The SDK session id is stored on the run.
- **The transcript is persisted to a durable, atlas-backed store** (Postgres metadata + object store for the JSONL), **not** the sandbox's `~/.claude/projects/...`. This is the hard requirement — resume is impossible if the transcript evaporates on teardown. Today atlas *captures* transcripts for telemetry (`transcript_parser`); we **promote that from read-only capture to the authoritative session store we rehydrate from.**
- **Execution model = resume-per-turn** (default). Each turn: load the session from the durable store → resume the SDK session → append the new user message → run to a stop → persist the updated transcript + emitted artifacts. This is stateless-worker-friendly (fits Railway) and needs no session affinity.
  - *Rejected alternative:* a long-lived per-session actor. Simpler for in-memory context but requires session affinity + a place to keep it warm; not worth it when resume-from-durable-store gives the same correctness.
- **VM reuse (§7):** the Freestyle VM may be kept warm across turns for speed (warm-VM reuse #308), but correctness **never depends on it** — the durable store + resume mean any VM (warm or freshly spun) continues the chat.

**Turn lifecycle:**
1. Resolve session (or open a new `AgentRun`); provision sandbox with the pinned repo checkout + scoped creds (§6).
2. Rehydrate: SDK `resume=session_id` from the durable transcript.
3. Re-inject project memory as the system prompt (§3) — cheap, keeps memory fresh & pinned.
4. Run the turn; stream frames into the run timeline; log every tool call (§5).
5. Persist: updated transcript → durable store; any `emit_spec` / memory proposals → atlas.

---

## 3. Project memory model (closes seam: what CLAUDE.md contains, and who owns it)

**Canonical artifact: a governed `agent-memory` document category in atlas.** Not a VM file, not ad-hoc prompt glue. Reasons: it inherits atlas's doc model — versioning, per-tenant scoping, readiness gates, and human approval — which a flat `CLAUDE.md` cannot give.

- **`build_project_memory(db, repo, document)`** composes the run's CLAUDE.md string from:
  - the repo's `agent-memory` / `conventions` / `architecture` docs (human-curated, governed),
  - recorded decisions — answered `SpecQuestion` pairs (`spec_questions.answered_pairs`),
  - the target spec (title + current draft),
  - (later) tech-stack summary + related reference specs.
- **Delivery = injection**, not files: `system_prompt = {preset: "claude_code", append: <memory>}`, `setting_sources=[]`. Isolation is the default — the user's own repo `CLAUDE.md` never auto-loads unless we explicitly choose to.
- **Refresh policy:** re-inject on every turn/resume (it's cheap and keeps memory current); the transcript carries conversational context, the system prompt carries durable memory. Prompt-cache the memory block to control cost.

**Write-back (MEMORY.md-style learning), human-gated.** The agent may *propose* memory, never silently mutate it:
- An in-process **`propose_memory(fact, rationale)`** tool writes a **draft revision** of the `agent-memory` doc (or a pending note in the context supply chain), status `in_review`.
- A **human approves** it (existing `_require_human` / readiness gate) before it becomes authoritative memory. This is a direct application of "accountability sits with humans — agents execute, humans release." Ties into the existing `reflection.py → skills` loop.
- Net: durable memory grows deliberately and auditably; nothing depends on a file the sandbox throws away.

---

## 4. Context management (closes seam: window/compaction)

A full chat accumulates memory + many turns + large tool outputs (file reads, MCP payloads) → context-window pressure.

- **Rely on the SDK's compaction** for the *transcript*. Safe because the two things that must never be lost are structurally protected: (a) durable memory is re-injected each turn (not subject to transcript compaction), and (b) the deliverable is captured via `emit_spec` into atlas, not scraped from prose.
- **Curate tool output at the source:** cap `Read`/`Grep` result sizes, prefer summarized MCP responses, so tool noise doesn't crowd out intent or force premature compaction.
- **Budget:** reserve headroom for the injected memory + the current spec draft; everything else is compressible history.

---

## 5. Tooling, MCP, and the read-only guard

Three tool sources, all wired in the scaffold:
- **atlas `ros` MCP (HTTP, read):** `assemble_context`, `get_document`, `list_documents`, `get_prior_directions`, `search_code` — atlas grounding it already exposes.
- **Linear/Jira MCP (HTTP, read-only, per-workspace PAT):** pull linked-ticket context. Headless → **service-account/API tokens, never interactive OAuth.**
- **Repo tools:** built-in `Read`/`Grep`/`Glob` over the checkout `cwd`.

**Read-only is enforced two ways (defense in depth):**
- `allowed_tools` lists only read tools + `emit_spec`/`propose_memory`.
- A **`PreToolUse` hook** logs *every* tool call into the run timeline (audit) and **denies** any mutating tool (`create/update/transition/…`), even if a server exposes it.

Write-back / tracker sync stays in the **deterministic integration layer** (the Linear↔Jira sync epic) — the LLM is never the sync mechanism.

---

## 6. Scoping & isolation (closes seam: right data, per tenant, across resumes)

"Context correct" ultimately means the tools point at the *right* scope, consistently across every turn/resume:
- **atlas MCP:** a short-lived, **run-scoped token** authorizing only this workspace/repo's reads.
- **Repo checkout:** pinned to a specific branch/commit (and, for spec work, the pinned spec revision — reuse the planner's lock/pin discipline) so grounding doesn't drift mid-chat.
- **Tracker creds:** resolved **per workspace**, encrypted at rest (mirror `ai_stage_resolver`'s per-workspace pattern), injected per run — never baked, never shared.
- **On resume:** the same scope must be re-provisioned identically; scope is stored on the `AgentRun`, not inferred.

---

## 7. Execution environment — Freestyle only (DECIDED)

**Agent runs standardize on Freestyle; E2B is dropped as the agent path.** The full-chat spec writer runs the Claude Agent SDK **inside a Freestyle VM, one per active chat session.** (Today `apps/api`'s agent path is the E2B orchestrator running `claude -p`, atlas #259 M5; `freestyle-svc` currently does preview/build VMs. This decision moves agent execution onto Freestyle, whose image already bakes Claude Code, #310.)

**VM ↔ session lifecycle** — a chat is long-lived and intermittent; a VM is billable compute. Reconciled by:
- **Warm VM per session:** reuse the same Freestyle VM across turns while it's alive — keep its `env_id`/vmId on the `AgentRun`, check `preview_alive`/`alive` (#308) before each turn. Fast path; preserves in-VM state within a burst.
- **Resume from the durable store when the VM is gone (§2):** the authoritative transcript lives in atlas, so a freshly spun VM continues the chat. This is *why* §2's durable session store is non-negotiable — the VM is disposable even though the chat "lives in Freestyle."
- **Idle policy:** tear the VM down after an idle TTL; the next turn re-spins + resumes.

**`freestyle-svc` must grow an agent-run contract.** Today `freestyle_client.py` only provisions previews (`create_preview`/`status`/`alive`). For chat we need `freestyle-svc` (Node) to expose an **agent-turn endpoint**: start-or-resume the SDK in the VM for a session, feed the user message, and stream frames (thinking / tool-calls / `emit_spec`) back over the run channel. Either extend `run_recipe` (#304/#305) or add a dedicated `/agent/run`. Bake **`claude-agent-sdk` + our MCP wiring** into the Freestyle image (Claude Code is already baked in, #310).

**Secrets + checkout — per session, per tenant, never baked:** inject `ANTHROPIC_API_KEY`, the atlas run-scoped MCP token, tracker PATs, and the git token via the VM `env` (`create_preview` already accepts `env`); the VM clones the repo at the **pinned commit/spec revision** (reuse the preview checkout) as the SDK `cwd`.

**E2B:** deprecated for agent execution (keep only as emergency fallback, or remove once coding delegation also migrates). Moving the coding agent off E2B is separate from this doc.

---

## 8. Streaming, capture, telemetry

- Stream assistant frames into the existing run timeline (`on_delta` → run-stream SSE) so the Builder chat renders live.
- `emit_spec` captures the final structured spec; `propose_memory` captures learning; both land in atlas.
- Reuse the existing telemetry capture (`AgentTraceEvent`) — the `PreToolUse` audit events flow through it.

---

## 9. Correctness invariants (the "is context set correctly?" checklist)

Context is correct **iff all hold**:
1. Session transcript persists to a **durable, atlas-backed** store (never VM-local) and each turn **resumes** it.
2. Durable **memory is re-injected** every turn; the `agent-memory` doc is the single source of truth.
3. Tool **scope is pinned** at session creation (run token, repo commit/revision, tracker creds) and re-provisioned identically on resume.
4. Compaction can drop transcript noise but **never** the injected memory or the `emit_spec` contract.
5. Every tool call is **read-only + logged**; writes are denied and go through governed paths only.
6. All creds/scope are **per-tenant**; nothing baked or shared across workspaces.

Violate any one → the model silently loses history or grounds on wrong data (the worst failure mode: it *looks* like it's working).

---

## 9a. Chat turn contract (P3) — how follow-up prompts drive tools/skills

After the first generation, the spec chat is multi-turn on the document's session. Each turn:

1. **User prompt** → `POST /agent/run { resume: sdk_session_id, reuseVmId: vm_id, keepWarm: true, userPrompt }`.
2. **Agent (warm VM)** reads (`Read/Grep/Glob`, atlas `ros` read MCP, tracker read) and invokes the
   **baked `ros` skills** (`~/.claude/skills`), then produces an assistant message **plus, when the
   turn implies a change, a structured *proposal*** via a proposal tool.
3. **Result** `{ sessionId, vmId, frames[], proposals[] }`.
4. **Atlas** streams `frames` into the Builder chat and renders each proposal as an **apply-gate**;
   on apply the **worker persists deterministically**.

**Tools = read-only + *proposal* tools (never direct writes):**
- `emit_spec(markdown[, sections/acs])` → proposed revision → apply = `POST /documents/{id}/revisions`
  (re-extracts structure, stable IDs preserved) — reuses the refine propose→diff→apply.
- `propose_plan(...)` → the existing **PlanDialog** → human **Create** (governed).
- `propose_memory(...)` → draft `agent-memory` revision → human approve.

**Skills** are baked into the VM image; prompts auto-select them (SDK), or an explicit slash-command
sets the turn config:

| Slash command | `userPrompt` preset | Emphasized tools/skill |
|---|---|---|
| `/refine <x>` | "Refine the spec: <x>" | `emit_spec` + repo read |
| `/ask <q>` | "<q>" | read tools only (no proposal) |
| `/plan` | "Decompose into an epic + INVEST stories" | `propose_plan` |
| `/coverage` | "Which requirements lack tests/issues?" | read + atlas `ros` |

**Governance invariant:** the agent *proposes*; atlas *applies*. No write creds in the VM — the
autonomy-vs-governance line holds through every chat turn.

## 10. Rollout

1. **Phase 0 (done):** gated scaffold `spec_writer_sdk.py` (#476), inert.
2. **Phase 0.5 — Freestyle agent foundation:** bake `claude-agent-sdk` + MCP wiring into the Freestyle image; add the `freestyle-svc` agent-run endpoint (start/resume SDK in a VM, stream frames back); inject secrets + pinned checkout via `env`; deprecate E2B for agent runs. Everything below runs **inside the Freestyle VM**. (Closes §7.)
3. **Phase 1 — single-shot SDK path (in a Freestyle VM):** repo `Read/Grep/Glob` + atlas MCP + injected memory + `emit_spec`; no resume. Proves grounding & memory. A/B vs today's `stream_llm`. (Closes seams §3, §5, §6; avoids §2.)
3. **Phase 2 — durable session store:** promote transcript capture → authoritative store; implement resume. (Closes §2.)
4. **Phase 3 — full chat:** multi-turn Builder chat on the resumed session, compaction tuned. (Closes §4.)
5. **Phase 4 — tracker MCP + write-back:** per-workspace Linear/Jira read tools; `propose_memory` with human approval. (Closes §3 write-back.)

Everything stays behind `SPEC_WRITER_SDK_ENABLED` until a phase proves out.

---

## 11. Open questions

- Durable transcript store: full JSONL in object store vs normalized events in Postgres vs both (metadata in PG, blob in object store) — **leaning both**.
- Memory refresh: pin at session start vs re-inject-per-turn — **leaning re-inject** (cheap, current); confirm against prompt-cache economics.
- Session TTL / eviction + what "reopen an old chat" means for a spec whose revision has since changed (staleness policy, reuse planner pin semantics).
- Sandbox warm-pool vs cold-start per turn (latency vs cost for interactive chat).
