"""Agent run cost (nhi.8 / Atlas Stream D quick-win #4).

Turns ``AgentRun.total_tokens`` into ``total_cost`` (USD) via the ``model_prices`` table,
and rolls cost up per issue across the runs that worked it.

Cost is APPROXIMATE: ``total_tokens`` is undifferentiated (input + output + cache summed),
so we apply a single ``blended_per_1k`` rate, not separate input/output pricing. Prices are
operator-editable rows; a model with no exact match falls back to the ``'default'`` row, and
if no price is resolvable the cost is left ``None`` (never guessed).
"""

import logging
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun, RunBead, ModelPrice

logger = logging.getLogger(__name__)

_DEFAULT_KEY = "default"
_QUANT = Decimal("0.0001")  # total_cost is Numeric(12,4)


def _blended_rate(db: Session, model: Optional[str]) -> Optional[Decimal]:
    """The blended USD-per-1K rate for a model: exact match, else the 'default' row, else None."""
    row = None
    if model:
        row = db.query(ModelPrice).filter(ModelPrice.model == model).first()
    if row is None:
        row = db.query(ModelPrice).filter(ModelPrice.model == _DEFAULT_KEY).first()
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
