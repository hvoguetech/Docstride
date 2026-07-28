# Runbook — bring the Freestyle agentic spec writer online

Turns on the code shipped for epic #477 (P0.5 #478 + P1 #479). **All code is committed and inert**
behind `SPEC_WRITER_SDK_ENABLED` (default OFF); these are the environment steps to make it run.

Order matters: **rebuild the image → deploy freestyle-svc → smoke-test the VM path → wire atlas + flip
the flag (qa first)**. Rollback at any point = unset `SPEC_WRITER_SDK_ENABLED`.

Project: `delightful-flow` (`14f5d98c-5a24-4fd0-aa12-214359362ffd`). freestyle-svc serviceId is in
Railway; it already holds `FREESTYLE_API_KEY` + `FREESTYLE_SERVICE_SECRET`.

---

## Step 1 — Rebuild the Freestyle snapshot (bake `claude-agent-sdk`)

`build-image.ts` builds a fresh snapshot with the toolchain (now incl. the SDK) and verifies it.

```bash
cd freestyle-svc
npm ci && npm run build
# runs LOCALLY with the service's Railway env injected; creates a real VM, snapshots, prints the id
railway run --service freestyle-svc --environment production -- node dist/build-image.js
```

**Confirm in the output:**
- `claude --version` prints (Claude Code baked in, #310), **and**
- `agent-sdk-ok` appears (the new `import claude_agent_sdk` check), **and**
- a final `FREESTYLE_SNAPSHOT_ID=<snap_...>` with `SUCCESS`.

If it prints `no-agent-sdk`, the pip install in `TOOLCHAIN_STEPS` failed — check the builder log; the
run is non-fatal by design so it will still snapshot without the SDK.

**Set the new snapshot on the service** (dashboard is the reliable path; CLI shown too):
```bash
railway variables --set "FREESTYLE_SNAPSHOT_ID=<snap_...>" --service freestyle-svc --environment production
```

---

## Step 2 — Deploy freestyle-svc (ships `POST /agent/run`)

Deploy the committed ref from a clean detached worktree (per the deploy quirk — never from the linked
main dir):

```bash
REF=<context--HEAD sha ≥ c8c822b> scripts/deploy.sh freestyle-svc
```

`scripts/deploy.sh` self-verifies via `railway deployment list` (⚠️ if it reports a false "FAILED",
the worktree wasn't linked — see the railway-worker-deploy-quirk memory; confirm real status with
`railway deployment list --service freestyle-svc`).

**Smoke-test the endpoint directly** (no atlas involved — proves the VM runs the SDK end to end):
```bash
curl -sS -X POST "$FREESTYLE_SERVICE_URL/agent/run" \
  -H "Authorization: Bearer $FREESTYLE_SERVICE_SECRET" \
  -H 'Content-Type: application/json' \
  -d '{
    "userPrompt": "Write a one-paragraph product spec for a TODO API, then call emit_spec with it.",
    "systemPrompt": "You are a precise spec writer.",
    "anthropicApiKey": "<an Anthropic key>",
    "repoUrl": "https://github.com/<any small public repo>",
    "model": "<SPEC_EXTRACTION_MODEL value>"
  }'
```
Expect `{ "ok": true, "vmId": "...", "spec": "…", "frames": [ … {"type":"tool_call", ...} … ] }`.
`ok:false` with `error` → read `error`; a timeout means the SDK/driver didn't finish (check the
snapshot actually has `claude-agent-sdk`).

---

## Step 3 — Wire atlas + flip the flag (do this in **qa** first)

Spec runs execute on the **worker** (via the run dispatcher), so set these on **worker _and_ api**
(shared config) in the target environment:

| Var | Value | Notes |
|---|---|---|
| `FREESTYLE_SERVICE_URL` | freestyle-svc private URL | likely already set (previews use it) |
| `FREESTYLE_SERVICE_SECRET` | shared secret | already set for previews |
| `ATLAS_MCP_URL` | **public** URL of the `mcp` service | must be reachable **from the Freestyle VM** (external), not the private URL |
| `SPEC_WRITER_SDK_ENABLED` | `true` | the master switch |

```bash
# qa example
railway variables --set "SPEC_WRITER_SDK_ENABLED=true" --set "ATLAS_MCP_URL=https://<mcp-public-host>" \
  --service worker --environment qa
railway variables --set "SPEC_WRITER_SDK_ENABLED=true" --set "ATLAS_MCP_URL=https://<mcp-public-host>" \
  --service api --environment qa
```

⚠️ **The flag is GLOBAL** — once on, every repo-bound spec run uses the SDK path (repo-less workspace
specs are unaffected; they have no `github_url`). The built-in fallback keeps it safe (any failure →
single-shot writer), but validate in **qa** before prod. A per-workspace gate can be added later if you
want a narrower rollout.

**A/B / validation (qa):**
1. Baseline: with the flag OFF, generate a spec for a repo-bound doc — note the result.
2. Flip ON (above), regenerate the same spec.
3. Inspect the run timeline: `tool_call` frames (`Read`/`Grep`/`Glob`) prove the agent read the real
   repo; compare spec quality/specificity vs the baseline.

**Run-scoped atlas MCP token (deferred, #479):** until minted, the VM's calls to the atlas `ros` MCP
will 401 — **repo `Read/Grep/Glob` grounding still works**, so P1's grounding win is testable now.
Minting the token (a short-lived bearer scoped to the run's workspace/repo reads) unlocks atlas
grounding; that's the remaining P1 code task.

---

## Rollback

`railway variables --set "SPEC_WRITER_SDK_ENABLED=false" --service worker --service api --environment <env>`
→ instant revert to the single-shot `stream_llm` writer. No deploy needed.

## Done-when
- freestyle-svc `/agent/run` smoke test returns a captured spec (Step 2). → **#478 can close.**
- A qa spec run with the flag on shows repo `tool_call` frames + a grounded spec vs baseline. → **#479
  can close** (after the run-scoped MCP token lands for full atlas grounding).
