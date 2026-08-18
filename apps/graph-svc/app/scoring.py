"""Confidence bands for LLM-derived findings (atlas #639, part of #629).

Every LLM-derived fact carries a 0..1 confidence; a band is the human-facing trust tier that fact sits in.
Shared by dedup suggestions and conflict findings so both surface the same vocabulary — the concrete
realization of #629's "keep LLM-extracted facts SUGGESTED until a human verifies". Thresholds are
hardcoded here for now; they become workspace/repo-configurable via #638.
"""
from __future__ import annotations

HIGH = 0.85          # confident enough to act on with a light review
FLOOR = 0.6          # below this a finding isn't surfaced at all


def band(confidence: float, floor: float = FLOOR) -> str:
    """`high` (≥0.85) · `needs-review` (floor–0.85) · `low` (<floor). Surfaced findings are only ever
    needs-review/high (low ones are filtered), but the band travels with the datum regardless."""
    c = float(confidence or 0)
    if c >= HIGH:
        return "high"
    if c >= floor:
        return "needs-review"
    return "low"
