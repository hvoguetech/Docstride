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
        _stage("business_research","Business profile (AI)", "llm",      "anthropic", "SPEC_EXTRACTION_MODEL"),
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
    key: str            # anthropic | openai | google | openrouter | onyx
    label: str


AI_PROVIDERS: Dict[str, AIProvider] = {
    "anthropic":  AIProvider("anthropic",  "Anthropic (Claude)"),
    "openai":     AIProvider("openai",     "OpenAI"),
    "google":     AIProvider("google",     "Google (Gemini)"),
    "openrouter": AIProvider("openrouter", "OpenRouter"),
    "onyx":       AIProvider("onyx",       "Onyx (KnowledgeHub)"),
}
PROVIDER_KEYS = tuple(AI_PROVIDERS.keys())

# Providers that can back an LLM (generation) stage — the choices offered by the per-stage
# provider picker. No stage *defaults* to google/openrouter, but an owner can point one at them
# (the key comes from that provider's slot). Embedding/KB providers are excluded.
LLM_PROVIDER_KEYS = ("anthropic", "openai", "google", "openrouter")

# LiteLLM model-id prefixes per provider. A per-stage model for a non-Anthropic provider is stored
# and dispatched as a LiteLLM-routable id (``gemini/…``, ``openrouter/…``); OpenAI ids stay bare
# (``gpt-4o``) since LiteLLM routes those natively. Anthropic uses its own SDK, no prefix.
_LITELLM_PREFIX = {"google": "gemini/", "openrouter": "openrouter/"}
# The prefixes a provider's OWN ids already carry, so we never double-prefix. This is per-provider
# on purpose: OpenRouter ids are ``vendor/model`` (e.g. ``anthropic/claude-3.5-sonnet``), which must
# still get the ``openrouter/`` prefix — a global "anthropic/ means anthropic" list would wrongly
# skip it. Only ``openrouter/`` marks an already-qualified OpenRouter id.
_OWN_PREFIXES = {
    "google": ("gemini/", "google/", "vertex_ai/"),
    "openrouter": ("openrouter/",),
}


def normalize_model_id(provider: str, model: str | None) -> str | None:
    """Return ``model`` as a LiteLLM-routable id for ``provider``.

    Prepends the provider prefix for google/openrouter when the id doesn't already carry the
    provider's own prefix, so ``gemini-1.5-pro`` → ``gemini/gemini-1.5-pro`` and
    ``anthropic/claude-3.5-sonnet`` (an OpenRouter id) → ``openrouter/anthropic/claude-3.5-sonnet``.
    A stage's model alone is then enough for :mod:`llm` to pick the right backend. Anthropic/OpenAI
    ids pass through. Empty/whitespace → None."""
    if not model or not model.strip():
        return None
    m = model.strip()
    p = (provider or "").lower()
    prefix = _LITELLM_PREFIX.get(p)
    if prefix and not m.startswith(_OWN_PREFIXES.get(p, ())):
        return prefix + m
    return m


def provider_from_model_id(model: str | None) -> str | None:
    """Infer the provider from a (possibly prefixed) model id, or None when ambiguous.

    Lets :mod:`llm` route on the resolved model alone (which carries the prefix) without every
    caller threading a provider through. Bare ``claude-…`` → anthropic; bare ``gpt-…``/``o[0-9]`` →
    openai; recognized prefixes → their provider."""
    if not model:
        return None
    m = model.strip().lower()
    if m.startswith(("openrouter/",)):
        return "openrouter"
    if m.startswith(("gemini/", "google/", "vertex_ai/")):
        return "google"
    if m.startswith(("anthropic/", "claude-")):
        return "anthropic"
    if m.startswith(("openai/", "gpt-", "o1", "o3", "o4", "chatgpt")):
        return "openai"
    return None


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
    # google/openrouter have no *default* stages but can back any LLM stage the owner points at
    # them — surface an "llm" kind so the card reads as a usable key slot, not an empty one.
    if not seen and provider in LLM_PROVIDER_KEYS:
        return ("llm",)
    return tuple(seen)


def stage_briefs_for_provider(provider: str) -> list[dict]:
    """Read-only breakdown of the stages a provider slot covers — so the config surface
    stays per-provider while the UI can still show which activities/models it drives."""
    out: list[dict] = []
    for k in stages_for_provider(provider):
        s = AI_STAGES[k]
        out.append({"stage": k, "label": s.label, "kind": s.kind, "model": s.default_model or None})
    return out
