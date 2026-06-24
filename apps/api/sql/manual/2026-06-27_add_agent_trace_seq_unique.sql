-- Enforce per-run seq uniqueness on agent_trace_events (bead ...-bh8).
--
-- seq was allocated read-then-insert (telemetry._next_seq used count(); runs.ingest used
-- max+1) with no lock, so concurrent/retried hook POSTs for one run could collide on
-- (run_id, seq) and — after ingest_transcript deletes superseded rows — count() reused a
-- still-live seq. The ingest paths now serialize allocation with FOR UPDATE on the run
-- row; this UNIQUE index is the hard backstop. create_all never ALTERs an existing table,
-- so the index lives here (the model's UniqueConstraint covers a fresh create_all DB).
--
-- Dated 2026-06-27 so it sorts AFTER 2026-06-26_drop_agentrun_dolt_snapshot.sql
-- (apply_manual_sql runs files in filename order).

-- 1) Heal any duplicate (run_id, seq) left by the pre-fix race before enforcing
--    uniqueness: densely resequence each run's events in their existing order. Guarded so
--    the (potentially large) rewrite only runs when duplicates actually exist.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM agent_trace_events
        GROUP BY run_id, seq HAVING COUNT(*) > 1
    ) THEN
        WITH renum AS (
            SELECT id,
                   ROW_NUMBER() OVER (
                       PARTITION BY run_id ORDER BY seq, created_at, id
                   ) - 1 AS new_seq
            FROM agent_trace_events
        )
        UPDATE agent_trace_events e
        SET seq = r.new_seq
        FROM renum r
        WHERE e.id = r.id AND e.seq <> r.new_seq;
    END IF;
END $$;

-- 2) Enforce uniqueness (idempotent; name matches the model's UniqueConstraint).
CREATE UNIQUE INDEX IF NOT EXISTS uq_agent_trace_events_run_seq
    ON agent_trace_events (run_id, seq);

-- 3) Drop the now-redundant non-unique index the unique one supersedes.
DROP INDEX IF EXISTS ix_agent_trace_events_run_seq;
