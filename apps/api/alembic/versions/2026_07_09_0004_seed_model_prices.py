"""Seed model_prices (+ backfill AgentRun.total_cost).

Data migration on top of 0003. The model_prices TABLE is in the 0001 baseline
(ModelPrice model); this seeds operator-editable blended USD prices per 1K tokens
so fresh installs have pricing for cost reporting, and backfills total_cost for
runs that already have token counts.

Idempotent: ON CONFLICT (model) DO NOTHING for the seed, and the backfill only
fills rows where total_cost IS NULL — so re-running (or running against an already
seeded/backfilled prod) is a no-op. On a fresh DB the backfill matches no rows.

Cost is APPROXIMATE: total_tokens is undifferentiated (input+output+cache), so we
apply blended_per_1k. These are DEFAULTS — adjust to your contract pricing.

Revision ID: 0004
Revises: 0003
"""

from alembic import op


revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


_SEED = """
INSERT INTO model_prices (id, model, input_per_1k, output_per_1k, blended_per_1k, effective_from, created_at)
VALUES
  (gen_random_uuid(), 'default',           0.003000, 0.015000, 0.006000, now(), now()),
  (gen_random_uuid(), 'claude-opus-4-8',   0.015000, 0.075000, 0.030000, now(), now()),
  (gen_random_uuid(), 'claude-opus-4',     0.015000, 0.075000, 0.030000, now(), now()),
  (gen_random_uuid(), 'claude-sonnet-4-6', 0.003000, 0.015000, 0.006000, now(), now()),
  (gen_random_uuid(), 'claude-sonnet-4',   0.003000, 0.015000, 0.006000, now(), now()),
  (gen_random_uuid(), 'claude-haiku-4-5',  0.000800, 0.004000, 0.001500, now(), now())
ON CONFLICT (model) DO NOTHING;
"""

# Exact model match first, then the 'default' fallback. Only fills NULL total_cost.
_BACKFILL_EXACT = """
UPDATE agent_runs r
SET total_cost = ROUND((r.total_tokens::numeric / 1000) * p.blended_per_1k, 4)
FROM model_prices p
WHERE r.total_cost IS NULL
  AND r.total_tokens IS NOT NULL AND r.total_tokens > 0
  AND p.model = r.model;
"""

_BACKFILL_DEFAULT = """
UPDATE agent_runs r
SET total_cost = ROUND((r.total_tokens::numeric / 1000) * p.blended_per_1k, 4)
FROM model_prices p
WHERE r.total_cost IS NULL
  AND r.total_tokens IS NOT NULL AND r.total_tokens > 0
  AND p.model = 'default';
"""


def upgrade() -> None:
    op.execute(_SEED)
    op.execute(_BACKFILL_EXACT)
    op.execute(_BACKFILL_DEFAULT)


def downgrade() -> None:
    # Remove only the seeded default rows; leave any operator-added/edited pricing
    # and the backfilled costs in place.
    op.execute(
        "DELETE FROM model_prices WHERE model IN "
        "('default','claude-opus-4-8','claude-opus-4','claude-sonnet-4-6',"
        "'claude-sonnet-4','claude-haiku-4-5');"
    )
