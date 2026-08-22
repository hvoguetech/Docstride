"""Catalog of AI stages — the fixed vocabulary the per-stage config layer configures.

Each AI activity in the product is a "stage". Provider/model/key are resolved per
(workspace, stage) via ai_stage_resolver.resolve_stage; this module is the single source of
truth for which stages exist, their kind (llm vs embedding — embedding stages are subject to
the re-index constraint), and the platform default provider/model used only when a stage's
own default is needed. See epic #356.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

from ..core.config import settings

# Provider kinds a stage can use.
PROVIDER_KINDS = ("llm", "embedding", "kb")


@dataclass(frozen=True)
class AIStage:
    key: str
    label: str
    kind: str                 # one of PROVIDER_KINDS
    default_provider: str     # anthropic | openai | onyx
    # Resolved lazily against settings so tests/env changes are reflected.
    default_model_setting: str = ""

    @property
    def default_model(self) -> str:
        return getattr(settings, self.default_model_setting, "") if self.default_model_setting else ""


def _stage(key, label, kind, provider, model_setting=""):
    return AIStage(key=key, label=label, kind=kind, default_provider=provider,
                   default_model_setting=model_setting)


# The ~14 AI stages. Order is display order.
AI_STAGES: Dict[str, AIStage] = {
    s.key: s for s in [
        _stage("spec_extraction",  "Spec extraction",      "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("spec_scoring",     "Spec quality scoring", "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("spec_structure",   "Spec structure check", "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("spec_agent",       "Spec agent / advisor", "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("spec_writer",      "Spec writer",          "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("doc_parse",        "Document parser (AI)", "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("spec_planner",     "Spec planner",         "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("reflect",          "Reflection memory",    "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("builder",          "Agent/recipe builder", "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("triage",           "Support triage",       "llm",       "openai",    "DEDUP_ADJUDICATION_MODEL"),
        _stage("assistant",        "Assistant",            "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("chat_intent",      "Chat intent router",   "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("known_issue_agent","Known-issue agent",    "llm",       "openai",    "DEDUP_ADJUDICATION_MODEL"),
        _stage("tech_stack",       "Tech-stack inference", "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("coding_agent",     "Coding agent",         "llm",       "anthropic", "SPEC_EXTRACTION_MODEL"),
        _stage("dedup",            "Ticket dedup",         "embedding", "openai",    "DEDUP_EMBEDDING_MODEL"),
        _stage("issue_similarity", "Issue similarity",     "embedding", "openai",    "DEDUP_EMBEDDING_MODEL"),
        _stage("code_index",       "Code index",           "embedding", "openai",    "DEDUP_EMBEDDING_MODEL"),
        _stage("context_assembly", "Context assembly",     "embedding", "openai",    "DEDUP_EMBEDDING_MODEL"),
        _stage("onyx",             "KnowledgeHub (Onyx)",  "kb",        "onyx"),
    ]
}

STAGE_KEYS = tuple(AI_STAGES.keys())


def is_stage(key: str) -> bool:
    return key in AI_STAGES


def get_stage(key: str) -> AIStage:
    try:
        return AI_STAGES[key]
    except KeyError:
        raise ValueError(f"unknown AI stage {key!r}")


def embedding_stages() -> tuple[str, ...]:
    """Stages whose model change requires a vector re-index (see #369)."""
    return tuple(k for k, s in AI_STAGES.items() if s.kind == "embedding")


# ── Providers ─────────────────────────────────────────────────────────────────────
# Config is set per PROVIDER (not per stage): a workspace configures the key for each
# provider once, and every stage on that provider inherits it. The per-stage *model*
# still comes from the stage's registry default (so OpenAI chat vs embedding stay
# distinct). See epic #356 / the Option-B consolidation.


@dataclass(frozen=True)
class AIProvider:
    key: str            # anthropic | openai | onyx  (matches AIStage.default_provider)
    label: str


AI_PROVIDERS: Dict[str, AIProvider] = {
    "anthropic": AIProvider("anthropic", "Anthropic (Claude)"),
    "openai":    AIProvider("openai",    "OpenAI"),
    "onyx":      AIProvider("onyx",      "Onyx (KnowledgeHub)"),
}
PROVIDER_KEYS = tuple(AI_PROVIDERS.keys())


def is_provider(key: str) -> bool:
    return key in AI_PROVIDERS


def get_provider(key: str) -> AIProvider:
    try:
        return AI_PROVIDERS[key]
    except KeyError:
        raise ValueError(f"unknown AI provider {key!r}")


def provider_for(stage_key: str) -> str:
    """The provider a stage resolves its key from."""
    return get_stage(stage_key).default_provider


def stages_for_provider(provider: str) -> tuple[str, ...]:
    """Stage keys whose config is drawn from this provider slot (display order)."""
    return tuple(k for k, s in AI_STAGES.items() if s.default_provider == provider)


def kinds_for_provider(provider: str) -> tuple[str, ...]:
    """Distinct stage kinds this provider serves (e.g. openai → llm + embedding)."""
    seen: list[str] = []
    for k in stages_for_provider(provider):
        kind = AI_STAGES[k].kind
        if kind not in seen:
            seen.append(kind)
    return tuple(seen)


def stage_briefs_for_provider(provider: str) -> list[dict]:
    """Read-only breakdown of the stages a provider slot covers — so the config surface
    stays per-provider while the UI can still show which activities/models it drives."""
    out: list[dict] = []
    for k in stages_for_provider(provider):
        s = AI_STAGES[k]
        out.append({"stage": k, "label": s.label, "kind": s.kind, "model": s.default_model or None})
    return out
