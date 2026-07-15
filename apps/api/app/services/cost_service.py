"""Agent run cost (nhi.8 / Atlas Stream D; litellm price map — atlas #262).

Turns a run's token usage into ``total_cost`` (USD) and rolls cost up per issue.

Cost source of truth, in priority order:
  1. An operator-set EXACT per-type ``model_prices`` row for the model (explicit override).
  2. **LiteLLM's maintained price map** (``litellm.model_cost``) — accurate per-model, per-type
     input/output/cache-read/cache-write rates, covering current Claude models. This is the
     default exact source (no hand-maintenance, updated with the litellm dependency).
  3. Blended ``model_prices`` rate over the undifferentiated total (approximate) — the fallback
     for split-less (pre-transcript) runs or unknown models.
If nothing resolves, cost is left ``None`` (never guessed). Exact cost needs the per-type token
split (from transcript ingest); ``cost_is_exact`` records which tier was used.
"""

import logging
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun, RunBead, ModelPrice

logger = logging.getLogger(__name__)

_DEFAULT_KEY = "default"
_QUANT = Decimal("0.0001")  # total_cost is Numeric(12,4)


def _price_row(db: Session, model: Optional[str]) -> Optional[ModelPrice]:
    """The price row for a model: exact match, else the 'default' row, else None."""
    row = None
    if model:
        row = db.query(ModelPrice).filter(ModelPrice.model == model).first()
    if row is None:
        row = db.query(ModelPrice).filter(ModelPrice.model == _DEFAULT_KEY).first()
    return row


def _litellm_cost(model: Optional[str], split: dict) -> Optional[Decimal]:
    """Exact USD cost from LiteLLM's maintained price map (``litellm.model_cost``).

    Uses per-token input/output/cache-read/cache-creation rates for the model (trying the bare
    name then the ``anthropic/`` prefix). Returns None when litellm is unavailable, the model
    isn't in the map, or base rates are missing — the caller then falls back to model_prices.
    Cache rates default to the input rate if the map omits them."""
    if not model:
        return None
    try:
        import litellm
        catalog = litellm.model_cost
    except Exception:  # pragma: no cover - litellm import/catalog issues → fall back
        return None
    rates = None
    for key in (model, f"anthropic/{model}"):
        if key in catalog:
            rates = catalog[key]
            break
    if not rates:
        return None
    inp = rates.get("input_cost_per_token")
    out = rates.get("output_cost_per_token")
    if inp is None or out is None:
        return None
    cr = rates.get("cache_read_input_token_cost")
    cc = rates.get("cache_creation_input_token_cost")
    cr = cr if cr is not None else inp
    cc = cc if cc is not None else inp
    i = int(split.get("input") or 0)
    o = int(split.get("output") or 0)
    r = int(split.get("cache_read") or 0)
    c = int(split.get("cache_creation") or 0)
    cost = (
        Decimal(str(inp)) * i
        + Decimal(str(out)) * o
        + Decimal(str(cr)) * r
        + Decimal(str(cc)) * c
    )
    if cost <= 0:
        return None
    return cost.quantize(_QUANT, rounding=ROUND_HALF_UP)


def _blended_rate(db: Session, model: Optional[str]) -> Optional[Decimal]:
    """The blended USD-per-1K rate for a model: exact match, else the 'default' row, else None."""
    row = _price_row(db, model)
    if row is None or row.blended_per_1k is None:
        return None
    return Decimal(row.blended_per_1k)


def compute_total_cost(db: Session, model: Optional[str], total_tokens: Optional[int]) -> Optional[Decimal]:
    """USD cost for a run from its model + total_tokens. None when tokens are missing/zero
    or no price is resolvable (so we never store a fabricated cost)."""
    if not total_tokens or total_tokens <= 0:
        return None
    rate = _blended_rate(db, model)
    if rate is None:
        return None
    cost = (Decimal(int(total_tokens)) / Decimal(1000)) * rate
    return cost.quantize(_QUANT, rounding=ROUND_HALF_UP)


def compute_cost_from_split(
    db: Session, model: Optional[str], split: dict
) -> tuple[Optional[Decimal], bool]:
    """Exact USD cost from a per-type token split, when per-type rates exist.

    ``split`` keys: ``input``, ``output``, ``cache_read``, ``cache_creation``. Returns
    ``(cost, is_exact)``. When the resolved price row carries all four per-type rates,
    cost is the sum of per-type ``tokens/1000 * rate`` and ``is_exact`` is True. Otherwise
    it falls back to the blended rate over the summed tokens (``is_exact`` False), and if
    even that is unresolvable returns ``(None, False)`` — never a fabricated cost."""
    i = int(split.get("input") or 0)
    o = int(split.get("output") or 0)
    r = int(split.get("cache_read") or 0)
    c = int(split.get("cache_creation") or 0)
    total = i + o + r + c

    # 1. An operator's EXACT per-type override for this specific model wins.
    row = _price_row(db, model)
    per_type = ("input_per_1k", "output_per_1k", "cache_read_per_1k", "cache_write_per_1k")
    if (
        row is not None and model and row.model == model
        and all(getattr(row, k) is not None for k in per_type)
    ):
        cost = (
            Decimal(i) / Decimal(1000) * Decimal(row.input_per_1k)
            + Decimal(o) / Decimal(1000) * Decimal(row.output_per_1k)
            + Decimal(r) / Decimal(1000) * Decimal(row.cache_read_per_1k)
            + Decimal(c) / Decimal(1000) * Decimal(row.cache_write_per_1k)
        )
        return cost.quantize(_QUANT, rounding=ROUND_HALF_UP), True

    # 2. LiteLLM's maintained price map — the default exact source (per-type, incl. cache).
    lc = _litellm_cost(model, split)
    if lc is not None:
        return lc, True

    # 3. Blended rate over the undifferentiated total (approximate).
    return compute_total_cost(db, model, total), False


def issue_cost(db: Session, issue) -> dict:
    """Roll up cost + tokens across every AgentRun that worked this issue (via RunBead),
    with a per-run breakdown. ``total_cost`` is None only when no run had a resolvable cost."""
    rows = (
        db.query(AgentRun)
        .join(RunBead, RunBead.run_id == AgentRun.id)
        .filter(RunBead.issue_id == issue.id)
        .all()
    )
    runs = list({r.id: r for r in rows}.values())  # dedupe (a run may link an issue once)

    total_cost = Decimal(0)
    have_cost = False
    total_tokens = 0
    by_run = []
    for r in runs:
        c = Decimal(r.total_cost) if r.total_cost is not None else None
        if c is not None:
            total_cost += c
            have_cost = True
        if r.total_tokens:
            total_tokens += int(r.total_tokens)
        by_run.append({
            "run_id": str(r.id),
            "agent_name": r.agent_name,
            "model": r.model,
            "status": r.status,
            "total_tokens": int(r.total_tokens) if r.total_tokens else 0,
            "total_cost": float(c) if c is not None else None,
        })

    return {
        "issue_number": issue.number,
        "run_count": len(runs),
        "total_tokens": total_tokens,
        "total_cost": float(total_cost) if have_cost else None,
        "currency": "USD",
        "cost_is_approximate": True,  # blended rate over undifferentiated total_tokens
        "by_run": by_run,
    }
