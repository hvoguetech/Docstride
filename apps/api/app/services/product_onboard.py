"""Flow 1 — onboard a product (atlas Product-centric workflow). Drop a product doc → draft a
structured Product Model to reflect back and confirm. Reuses the spec-writer LLM seam + workspace
creds, so it works wherever spec drafting works (and hard-fails with a clear message otherwise).
"""

import json
import logging
import re
from typing import Optional

from sqlalchemy.orm import Session

from . import ai_stage_resolver
from .llm import stream_llm

logger = logging.getLogger(__name__)

_SECTION_LISTS = ("personas", "features", "glossary", "decisions", "assumptions", "open_questions")

_SYSTEM = (
    "You are a senior product manager. Read the product document (and the BUSINESS CONTEXT, when given) "
    "and produce a structured Product Model as STRICT JSON. Reflect back ONLY what the material "
    "establishes — do not invent. For anything left unclear, add a concrete item to `open_questions` "
    "instead of guessing. Use the business context to ground the `thesis`, `identity`, and `personas` — "
    "the thesis should say why this product exists for THIS business and its users. Output JSON only, no "
    "prose, no code fences."
)

_SCHEMA = (
    '{'
    '"identity": "one-paragraph: what the product is and the problem it solves", '
    '"thesis": "why this product exists for this business and its users — the bet/value it represents", '
    '"personas": [{"name": "", "description": ""}], '
    '"features": [{"name": "", "description": ""}], '
    '"glossary": [{"term": "", "definition": ""}], '
    '"decisions": [{"decision": "", "rationale": ""}], '
    '"assumptions": ["short statement"], '
    '"open_questions": ["what is unknown or unstated"]'
    '}'
)


def _extract_json(text: Optional[str]) -> Optional[dict]:
    """Best-effort parse of a JSON object from the model's answer (tolerates code fences / prose)."""
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)   # first '{' … last '}'
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def draft_model(db: Session, product, source_text: str, business_context: Optional[str] = None) -> dict:
    """Draft a Product Model from ``source_text``, grounded in the business (``business_context``, #656).
    Raises ValueError (bad input) / RuntimeError (no creds or empty model) with a user-facing message."""
    text = (source_text or "").strip()
    if not text:
        raise ValueError("Nothing to onboard — paste a product doc or pick a document.")

    creds = ai_stage_resolver.effective_creds(db, product.workspace_id, "spec_writer")
    if not creds.api_key:
        raise RuntimeError(
            "The product onboarder isn't configured for this workspace yet — set an Anthropic key "
            "in AI settings (or enable the platform fallback).")

    biz = (business_context or "").strip()
    biz_block = f"=== BUSINESS CONTEXT (the company this product serves) ===\n\"\"\"\n{biz[:6000]}\n\"\"\"\n\n" if biz else ""
    user = (
        f"Produce the Product Model as JSON with exactly this shape:\n{_SCHEMA}\n\n"
        f"{biz_block}=== PRODUCT DOCUMENT ===\n\"\"\"\n{text[:24000]}\n\"\"\""
    )
    out = stream_llm(_SYSTEM, user, model=creds.model, api_key=creds.api_key,
                     on_delta=None, thinking=False)
    model = _extract_json(out)
    if not model:
        raise RuntimeError(
            "The onboarder couldn't produce a model from that document — try a clearer product doc.")

    # Normalise so the UI can render every section without null checks.
    model["identity"] = str(model.get("identity") or product.description or "").strip()
    model["thesis"] = str(model.get("thesis") or "").strip()
    for key in _SECTION_LISTS:
        val = model.get(key)
        model[key] = val if isinstance(val, list) else []
    return model
