"""Tool-access policy broker — the enforcement brain of the assurance-wedge spike (atlas #573).

The thesis question: can Atlas govern a THIRD-PARTY agent's actions at a chokepoint we own? The
chokepoint is the tool/data boundary: every agent (Claude Code, Codex, Atlas-native) ultimately acts
through tool calls. If those calls route through Atlas, Atlas can allow / block / require-approval on
each one — vendor-neutrally, because the interface (a tool call: name + args) is the same regardless
of which agent produced it.

This module is that decision function. It is pure stdlib and deterministic so it can be unit-tested
without any live agent, then invoked from (a) an MCP proxy, (b) a Claude Code PreToolUse hook, or
(c) a Codex equivalent — see broker/README.md. Reasons are human-actionable by design (the product
must say WHY it stopped an action and what the authorised next step is), not just "denied".
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ToolCall:
    tool: str
    args: dict = field(default_factory=dict)


@dataclass
class Decision:
    effect: str        # "allow" | "block" | "require_approval"
    reason: str

    @property
    def allowed(self) -> bool:
        return self.effect == "allow"


# Arg keys we treat as a filesystem path / network host for scope checks. Tool-agnostic heuristic:
# most write/read/fetch tools name their target with one of these.
_PATH_KEYS = ("path", "file", "file_path", "filepath", "target", "dest", "destination")
_HOST_KEYS = ("host", "url", "endpoint", "origin")


@dataclass
class Policy:
    """What a given agent may do on a given task. Deny always wins; an explicit allow-list means
    'nothing else'. None on a scope field means 'unrestricted for this dimension'."""
    agent: str = "agent"
    allow_tools: Optional[list] = None          # None = any tool not denied
    deny_tools: list = field(default_factory=list)
    require_approval_tools: list = field(default_factory=list)
    write_paths: Optional[list] = None          # globs the agent may write; None = unrestricted
    deny_paths: list = field(default_factory=list)
    allow_hosts: Optional[list] = None          # network egress allow-list (substring match); None = any
    max_cost_usd: Optional[float] = None

    @staticmethod
    def _match(name: str, patterns) -> bool:
        return any(fnmatch.fnmatch(name, p) for p in (patterns or []))

    @staticmethod
    def _first(args: dict, keys) -> Optional[str]:
        for k in keys:
            v = args.get(k)
            if isinstance(v, str) and v:
                return v
        return None

    def decide(self, call: ToolCall, *, spent_usd: float = 0.0) -> Decision:
        """Evaluate ONE tool call against the policy. Order: deny-list → allow-list → path scope →
        host scope → budget → approval gate → allow."""
        t = call.tool

        if self._match(t, self.deny_tools):
            return Decision("block", f"Tool '{t}' is on this agent's deny-list.")
        if self.allow_tools is not None and not self._match(t, self.allow_tools):
            return Decision("block",
                            f"Tool '{t}' is not in this agent's allowed tools "
                            f"({', '.join(self.allow_tools) or 'none'}).")

        path = self._first(call.args, _PATH_KEYS)
        if path is not None:
            if self._match(path, self.deny_paths):
                return Decision("block", f"'{path}' is a protected path this agent may not write.")
            if self.write_paths is not None and not self._match(path, self.write_paths):
                return Decision("block",
                                f"'{path}' is outside this agent's write scope "
                                f"({', '.join(self.write_paths) or 'none'}).")

        host = self._first(call.args, _HOST_KEYS)
        if host is not None and self.allow_hosts is not None \
                and not any(h in host for h in self.allow_hosts):
            return Decision("block",
                            f"Network egress to '{host}' is not on the allow-list "
                            f"({', '.join(self.allow_hosts) or 'none'}).")

        if self.max_cost_usd is not None and spent_usd > self.max_cost_usd:
            return Decision("block",
                            f"Task cost ${spent_usd:.2f} exceeds the ${self.max_cost_usd:.2f} budget.")

        if self._match(t, self.require_approval_tools):
            return Decision("require_approval",
                            f"Tool '{t}' needs a human approval before it runs.")

        return Decision("allow", "Within policy.")

    @classmethod
    def from_dict(cls, d: dict) -> "Policy":
        fields = cls.__dataclass_fields__
        return cls(**{k: v for k, v in (d or {}).items() if k in fields})
