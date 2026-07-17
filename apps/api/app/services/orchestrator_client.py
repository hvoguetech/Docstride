"""Orchestrator client — dispatch a `claude -p` E2B run from the API (atlas #259 M5).

The missing API→orchestrator wire: posts to the E2B orchestrator's ``/run`` so a LangGraph
code-node can delegate the actual coding to a sandboxed ``claude -p`` run. Thin + fail-safe:
disabled (returns ``None``) when ``ORCHESTRATOR_URL`` is unset, so nothing breaks in dev/test.
The ``run_id`` is threaded through so the orchestrator forwards its stream-json + completion back
to this run's capture bridge (see api/agent_bridge).
"""

from __future__ import annotations

import json
import logging
import urllib.request
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    return bool(settings.ORCHESTRATOR_URL)


def dispatch_run(*, ws_id: str, prompt: str, run_id: str, repo_url: Optional[str] = None,
                 lane_id: Optional[str] = None, role: Optional[str] = None,
                 stack: Optional[str] = None, timeout: float = 10.0) -> Optional[dict]:
    """POST the orchestrator's ``/run`` to start a sandboxed ``claude -p`` run. Returns the
    orchestrator's ``{jobId, ...}`` (so the caller can correlate), or ``None`` when disabled /
    on failure — the caller decides whether that's fatal."""
    if not is_enabled():
        logger.info("orchestrator_client: ORCHESTRATOR_URL unset — dispatch is a no-op")
        return None
    body = {"wsId": ws_id, "prompt": prompt, "runId": run_id}
    if repo_url:
        body["repoUrl"] = repo_url
    if lane_id:
        body["laneId"] = lane_id
    if role:
        body["role"] = role
    if stack:
        body["stack"] = stack

    headers = {"Content-Type": "application/json"}
    if settings.ORCHESTRATOR_INTERNAL_SECRET:
        headers["Authorization"] = f"Bearer {settings.ORCHESTRATOR_INTERNAL_SECRET}"
    url = settings.ORCHESTRATOR_URL.rstrip("/") + "/run"
    try:
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode() or "{}")
    except Exception as e:
        logger.error("orchestrator_client.dispatch_run failed: %s", e)
        return None
