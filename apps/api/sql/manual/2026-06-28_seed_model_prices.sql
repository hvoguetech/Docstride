-- Seed model_prices + backfill AgentRun.total_cost (nhi.8 / Atlas Stream D quick-win #4).
--
-- The model_prices TABLE is created by create_all (the ModelPrice model). This file only
-- (1) seeds representative blended USD prices per 1K tokens and (2) backfills total_cost for
-- runs that already have token counts. Dated 2026-06-28 so it sorts AFTER create_all has run
-- and after 2026-06-27_add_agent_trace_seq_unique.sql.
--
-- Cost is APPROXIMATE: total_tokens is undifferentiated (input+output+cache summed), so we
-- store/apply blended_per_1k, not separate input/output rates. These are OPERATOR-EDITABLE
-- DEFAULTS — verify/update them to your contract pricing. 'default' is the fallback for any
-- model with no exact row. Idempotent: ON CONFLICT DO NOTHING + only fills NULL total_cost.

INSERT INTO model_prices (id, model, input_per_1k, output_per_1k, blended_per_1k, effective_from, created_at)
VALUES
  (gen_random_uuid(), 'default',           0.003000, 0.015000, 0.006000, now(), now()),
  (gen_random_uuid(), 'claude-opus-4-8',   0.015000, 0.075000, 0.030000, now(), now()),
  (gen_random_uuid(), 'claude-opus-4',     0.015000, 0.075000, 0.030000, now(), now()),
  (gen_random_uuid(), 'claude-sonnet-4-6', 0.003000, 0.015000, 0.006000, now(), now()),
  (gen_random_uuid(), 'claude-sonnet-4',   0.003000, 0.015000, 0.006000, now(), now()),
  (gen_random_uuid(), 'claude-haiku-4-5',  0.000800, 0.004000, 0.001500, now(), now())
ON CONFLICT (model) DO NOTHING;

-- Backfill: exact model match first, then the 'default' fallback. Only fills NULL.
UPDATE agent_runs r
SET total_cost = ROUND((r.total_tokens::numeric / 1000) * p.blended_per_1k, 4)
FROM model_prices p
WHERE r.total_cost IS NULL
  AND r.total_tokens IS NOT NULL AND r.total_tokens > 0
  AND p.model = r.model;

UPDATE agent_runs r
SET total_cost = ROUND((r.total_tokens::numeric / 1000) * p.blended_per_1k, 4)
FROM model_prices p
WHERE r.total_cost IS NULL
  AND r.total_tokens IS NOT NULL AND r.total_tokens > 0
  AND p.model = 'default';
