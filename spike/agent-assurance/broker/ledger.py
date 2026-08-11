"""Append-only JSONL decision ledger — the evidence trail behind every governed tool call.

Each brokered call writes one line: who (agent), what (tool + args), the decision + reason, and the
running cost. This is the raw material for the proof-of-work card (atlas #574): a tamper-evident record
of exactly what the agent was allowed/blocked from doing and why.
"""

from __future__ import annotations

import json
import os
from typing import Optional

from policy import ToolCall, Decision  # same-dir import; run tools from within broker/


class Ledger:
    def __init__(self, path: str = "assurance-ledger.jsonl"):
        self.path = path

    def record(self, *, agent: str, call: ToolCall, decision: Decision,
               spent_usd: float = 0.0, ts: Optional[float] = None) -> dict:
        row = {
            "ts": ts,
            "agent": agent,
            "tool": call.tool,
            "args": call.args,
            "effect": decision.effect,
            "reason": decision.reason,
            "spent_usd": spent_usd,
        }
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        return row
