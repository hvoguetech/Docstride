"""Structured-output parsing — the single place we pull JSON out of an LLM reply.

Spec generation and spec evaluation (planner decomposition, structure extraction, scoring) — and,
soon, repo-grounded generation — all need to extract a JSON object from a model's text reply, which
may be wrapped in a ```json code fence and/or surrounded by prose. That extraction was copy-pasted
across ``spec_planner`` / ``spec_structure`` / ``spec_scoring``; consolidating it here means the
streaming/JSON logic evolves in ONE place (the repo-attach work and the streaming work build on this
same parser instead of diverging copies).

Contract: tolerant + non-raising. Returns the parsed ``dict``, or ``None`` when there's nothing
parseable (empty, no object, or invalid JSON). Callers keep their own schema normalization + any
logging; this owns only the generic "text reply → JSON object" step.
"""

from __future__ import annotations

import json
import re
from typing import Optional

# A leading ```lang fence (```json / ``` / ```JSON …) and its trailing ``` — stripped when the
# whole reply is fenced. Prose-wrapped or mid-text fences are handled by the outermost-object grab.
_FENCE_RE = re.compile(r"^```[A-Za-z0-9]*[ \t]*\n?(.*?)\n?```$", re.DOTALL)


def extract_json(raw: str) -> Optional[dict]:
    """Pull the outermost JSON object out of an LLM reply.

    Handles an optional ```json/``` code fence and leading/trailing prose around the object.
    Returns the parsed dict, or ``None`` if empty / no object found / invalid JSON. Never raises.
    """
    if not raw:
        return None
    s = raw.strip()
    m = _FENCE_RE.match(s)
    if m:
        s = m.group(1).strip()
    # If it isn't already a bare {...}, grab the outermost object (drops surrounding prose).
    if not (s.startswith("{") and s.endswith("}")):
        start, end = s.find("{"), s.rfind("}")
        if start == -1 or end == -1 or end < start:
            return None
        s = s[start:end + 1]
    try:
        obj = json.loads(s)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None
