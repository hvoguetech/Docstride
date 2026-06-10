"""Agent Dispatch Service — notifies agents when work is ready.

Sends webhook payloads to configured agent endpoints when specs are
synced to beads. Supports any agent (Claude Code, Codex, Devin, custom).
"""

import json
import hashlib
import hmac
import logging
import urllib.request
from datetime import datetime, timezone
from typing import Optional, List

logger = logging.getLogger(__name__)


def _sign_payload(payload: bytes, secret: str) -> str:
    """Create HMAC-SHA256 signature for webhook payload."""
    return hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


async def dispatch_to_agent(
    webhook_url: str,
    bead_id: str,
    section_title: str,
    context_url: str,
    repo_clone_url: str = "",
    acceptance_criteria: list = None,
    webhook_secret: str = None,
) -> dict:
    """Send a work assignment to an agent via webhook.

    The agent receives everything it needs to start working:
    - bead_id to track
    - context_url to fetch full spec + ACs + constraints
    - repo_clone_url to clone
    - acceptance_criteria summary for quick reference
    """
    payload = {
        "event": "work_assigned",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "bead_id": bead_id,
        "section_title": section_title,
        "context_url": context_url,
        "repo_clone_url": repo_clone_url,
        "acceptance_criteria": acceptance_criteria or [],
        "instructions": {
            "1_snapshot": f"POST /agent/snapshot?bead_id={bead_id}&agent_name=<your_name>",
            "2_lock": f"POST /agent/lock-section?section_bead_id={bead_id}&agent_name=<your_name>",
            "3_work": "Read spec, write code, write tests for each AC",
            "4_evidence": "POST /agent/update-ac-status for each AC with evidence (PR URL, test path)",
            "5_check": f"GET /agent/pre-close-check?bead_id={bead_id}",
            "6_close": f"POST /beads/{bead_id}/close?reason=<summary>",
        },
    }

    payload_bytes = json.dumps(payload).encode()

    headers = {"Content-Type": "application/json"}
    if webhook_secret:
        signature = _sign_payload(payload_bytes, webhook_secret)
        headers["X-Webhook-Signature"] = f"sha256={signature}"

    try:
        req = urllib.request.Request(
            webhook_url,
            data=payload_bytes,
            headers=headers,
            method="POST",
        )
        response = urllib.request.urlopen(req, timeout=10)
        status_code = response.getcode()
        logger.info(
            "Agent webhook dispatched for bead %s to %s — HTTP %d",
            bead_id, webhook_url, status_code,
        )
        return {"dispatched": True, "bead_id": bead_id, "status_code": status_code}
    except Exception as e:
        logger.error("Agent webhook failed for bead %s to %s: %s", bead_id, webhook_url, e)
        return {"dispatched": False, "bead_id": bead_id, "error": str(e)}


async def dispatch_batch(
    webhook_url: str,
    beads: List[dict],
    context_base_url: str,
    repo_clone_url: str = "",
    webhook_secret: str = None,
) -> dict:
    """Send a batch of work assignments in a single webhook call.
    More efficient than one call per bead when syncing a full spec."""

    payload = {
        "event": "batch_work_assigned",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "total_beads": len(beads),
        "context_base_url": context_base_url,
        "repo_clone_url": repo_clone_url,
        "assignments": [
            {
                "bead_id": b["bead_id"],
                "section_title": b["section_title"],
                "acceptance_criteria": b.get("acceptance_criteria", []),
            }
            for b in beads
        ],
        "instructions": {
            "workflow": "For each assignment: snapshot → lock → code → test → mark ACs → pre-close-check → close",
            "context": f"GET {context_base_url}/agent/context?issue_number=<N> for full spec",
            "ac_status": "POST /agent/update-ac-status with evidence for each AC",
            "gate": "GET /agent/pre-close-check?bead_id=<id> before closing",
        },
    }

    payload_bytes = json.dumps(payload).encode()

    headers = {"Content-Type": "application/json"}
    if webhook_secret:
        signature = _sign_payload(payload_bytes, webhook_secret)
        headers["X-Webhook-Signature"] = f"sha256={signature}"

    try:
        req = urllib.request.Request(
            webhook_url,
            data=payload_bytes,
            headers=headers,
            method="POST",
        )
        response = urllib.request.urlopen(req, timeout=15)
        status_code = response.getcode()
        logger.info(
            "Agent batch webhook dispatched (%d beads) to %s — HTTP %d",
            len(beads), webhook_url, status_code,
        )
        return {"dispatched": True, "total": len(beads), "status_code": status_code}
    except Exception as e:
        logger.error("Agent batch webhook failed to %s: %s", webhook_url, e)
        return {"dispatched": False, "total": len(beads), "error": str(e)}
