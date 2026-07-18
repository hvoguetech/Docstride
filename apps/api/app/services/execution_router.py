"""Execution routing — decide the E2B autonomous path vs the Freestyle interactive path (#259).

Two execution routes now sit on the RunEngine port; this is the single place that picks between
them, so the policy is explicit and testable instead of hardcoded per launcher:

- ``coding_agent`` — E2B microVM: isolated, autonomous, verify-by-tests, discrete human gates.
- ``preview``      — Freestyle env + Neon branch: live preview URL, continuous visual iteration.

Decision priority (deterministic on purpose — you want to *know* why work went to the isolated
vs the live-preview path, since their security postures differ):

    explicit override  →  intent (from the entry point)  →  repo default  →  autonomous (safe default)

Guard: never route to ``preview`` when it isn't configured (no Neon/Freestyle keys) — fall back to
autonomous so a misroute can't strand work on a disabled engine.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

ROUTE_AUTONOMOUS = "coding_agent"     # E2B — isolated, gated, tests
ROUTE_INTERACTIVE = "preview"          # Freestyle + Neon — live preview, visual HITL
_VALID_ROUTES = {ROUTE_AUTONOMOUS, ROUTE_INTERACTIVE}

# Entry-point intents that map to a route (case-insensitive).
_INTERACTIVE_INTENTS = {"interactive", "preview", "build_app", "app_builder"}
_AUTONOMOUS_INTENTS = {"autonomous", "task", "implement", "coding"}


def _decide(repository, *, intent, override) -> str:
    # 1. Explicit override wins (a caller/UI that forces a specific runtime).
    if override in _VALID_ROUTES:
        return override
    # 2. Intent from the entry point ("build an app interactively" vs "implement this task").
    if intent:
        i = intent.strip().lower()
        if i in _INTERACTIVE_INTENTS:
            return ROUTE_INTERACTIVE
        if i in _AUTONOMOUS_INTENTS:
            return ROUTE_AUTONOMOUS
    # 3. Per-project default (forward-compatible: None until an execution_mode setting exists).
    default = getattr(repository, "execution_mode", None)
    if default in _VALID_ROUTES:
        return default
    if default == "interactive":
        return ROUTE_INTERACTIVE
    if default == "autonomous":
        return ROUTE_AUTONOMOUS
    # 4. Default to the interactive preview route (product choice: "show something built"). The
    #    guard in resolve_execution_route falls this back to autonomous when preview is unconfigured.
    return ROUTE_INTERACTIVE


def resolve_execution_route(repository, *, intent: str | None = None,
                            override: str | None = None) -> str:
    """Pick the execution runtime for a piece of work (see module docstring for priority).
    Never returns ``preview`` when the preview route is unconfigured — falls back to autonomous."""
    from . import preview_provisioning
    route = _decide(repository, intent=intent, override=override)
    if route == ROUTE_INTERACTIVE and not preview_provisioning.is_enabled():
        logger.info("execution_router: interactive requested but preview route not configured — "
                    "falling back to autonomous")
        return ROUTE_AUTONOMOUS
    return route


def launch_routed(db, *, repository, prompt: str = "", intent: str | None = None,
                  override: str | None = None, agent_user_id=None, issue=None,
                  spec_name: str | None = None, document_id=None) -> dict:
    """Resolve the route and launch through the matching launcher. Returns ``{route, run_id}``.
    ``document_id`` (a spec) becomes the interactive build's brief / living spec. This is the one
    entry that turns "two engines" into "one system"."""
    from . import coding_delegation, preview_provisioning
    route = resolve_execution_route(repository, intent=intent, override=override)
    if route == ROUTE_INTERACTIVE:
        run = preview_provisioning.launch_preview(
            db, repository=repository, spec_name=spec_name or (prompt[:40] or "preview"),
            document_id=document_id, prompt=prompt, agent_user_id=agent_user_id)
    else:
        run = coding_delegation.launch_coding_graph(
            db, repository=repository, prompt=prompt, agent_user_id=agent_user_id, issue=issue)
    return {"route": route, "run_id": str(run.id)}
