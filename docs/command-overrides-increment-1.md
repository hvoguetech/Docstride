# Command overrides — increment 1 (external workflow overrides a built-in capability)

**Goal.** Let a workspace point a built-in capability (starting with `/refine`) at an *external*
agentic workflow (crewai, LangGraph, a plain HTTP service, …). When the capability runs, we dispatch
the prompt + context to the bound external workflow and use its **validated JSON** in place of the
in-app LLM call. The rest of the flow (diff preview → Apply-as-revision) is unchanged.

This builds on the external-pipelines infra (`commands`, `command_invocations`, `command_triggers`,
HMAC signing) — a `Command` is already "an invocable slug bound to a minted scoped agent, delivered
push or pull". Increment 1 adds the *binding* of a command to a **capability** and a **synchronous**
dispatch that returns JSON inline.

## Decisions (locked)

- **Execution model:** **sync HTTP now**, async claim/outcome later. Increment 1 dispatches to a
  push-mode command's `endpoint_url` and awaits the JSON response in the same request. A pull-mode
  command cannot yet back a synchronous capability (async mode is the follow-up).
- **On failure (bound override errors / times out / returns invalid JSON):** **fail closed** — the
  capability returns a clear 4xx/5xx to the Builder. We do NOT silently fall back to the built-in
  prompt, so the user knows the external flow ran and broke. (No binding at all = built-in runs as
  today; that is not a failure.)

## Pieces

1. **`command_bindings` table** (migration `0113`, chained after cscf's `0112`). `(workspace_id, repository_id?, capability,
   command_id, enabled)`. A repo-scoped binding (`repository_id` set) overrides a workspace-default
   binding (`repository_id` NULL) overrides the built-in. Partial unique indexes keep one binding per
   `(workspace, capability)` and one per `(workspace, repo, capability)`.

2. **`capability_contract.py`** — the published, versioned JSON contract each capability's external
   workflow MUST return, plus a dependency-free `validate()`. For `refine`:

   ```jsonc
   { "content":  "<revised markdown spec>",   // REQUIRED — replaces the call_llm output
     "summary":  "<what changed>",             // optional
     "questions": [ { "prompt": "…" } ] }      // optional — new clarifying questions
   ```

   Invalid shape → `ContractError` → HTTP 422 with a precise reason. `describe()` serves the schemas
   so external authors know exactly what to return.

3. **`capability_override.resolve(db, repository, capability)`** — returns the bound, enabled
   `Command` (repo binding beats workspace binding), or `None`. Gated by `COMMAND_OVERRIDES_ENABLED`
   (kill-switch, default on).

4. **`command_dispatch.dispatch_sync(db, command, payload, timeout)`** — creates an invocation,
   POSTs an HMAC-signed envelope to `endpoint_url`, awaits the JSON body, records the outcome, and
   returns the parsed dict. Push-mode only; raises `DispatchError` on non-2xx / network / bad JSON /
   pull-mode.

5. **Hook in `refine_spec`** (`documents.py`, preview branch). Immediately before the `call_llm`:

   ```python
   cmd = capability_override.resolve(db, repository, "refine")
   if cmd is not None:
       out = command_dispatch.dispatch_sync(db, cmd, {..instruction, current_spec, qa, sections..})
       revised = capability_contract.validate("refine", out)["content"].strip()
   else:
       revised = call_llm(system, user, ...)          # unchanged built-in
   ```

   The external flow supplies `revised` where the LLM used to; the LLM-creds requirement is skipped
   when an override is bound.

6. **Binding CRUD** on `commands_ws_router` (owner-only): `POST/GET/DELETE
   /workspaces/{slug}/commands/bindings` + `GET /workspaces/{slug}/commands/capabilities` (contracts).

## What external authors implement (sync mode)

A push endpoint that accepts our signed envelope `{kind:"invoke", command, correlation_token,
invocation_id, workspace_id, payload}` (verify `X-Signature` = `sha256=<hmac>`), runs the workflow on
`payload`, and returns HTTP 200 with the capability's contract JSON as the body. Return within the
timeout (default 120s).

## Not in increment 1
- Async claim/outcome as a capability backer (long-running workflows) — the follow-up mode.
- Overrides for `generate` / `quality` / other capabilities — same three lines, added per capability.
- Binding-management UI (backend API only for now).
