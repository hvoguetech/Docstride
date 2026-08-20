"""Confidence bands for LLM-derived findings (atlas #639, part of #629).

Every LLM-derived fact carries a 0..1 confidence; a band is the human-facing trust tier that fact sits in.
Shared by dedup suggestions and conflict findings so both surface the same vocabulary — the concrete
realization of #629's "keep LLM-extracted facts SUGGESTED until a human verifies". Thresholds are
hardcoded here for now; they become workspace/repo-configurable via #638.
"""
from __future__ import annotations

HIGH = 0.85          # confident enough to act on with a light review
FLOOR = 0.6          # below this a finding isn't surfaced at all


def band(confidence: float, floor: float = FLOOR, high: float = HIGH) -> str:
    """`high` (≥high) · `needs-review` (floor–high) · `low` (<floor). Surfaced findings are only ever
    needs-review/high (low ones are filtered), but the band travels with the datum regardless. `floor`
    and `high` are the workspace/repo-configurable band cut-offs (atlas #638); they default to the
    module constants so callers that don't pass a policy keep the original behaviour."""
    c = float(confidence or 0)
    if c >= high:
        return "high"
    if c >= floor:
        return "needs-review"
    return "low"
