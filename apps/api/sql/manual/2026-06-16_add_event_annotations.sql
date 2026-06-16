-- nhi.10 Deep debugging — human 'why' notes pinned to trace events.
-- agent_event_annotations is a NEW table, so create_all() builds it automatically on
-- a fresh DB. This file documents the schema for environments where SQL is applied by
-- hand (agent_trace_events / users already exist from earlier migrations).
--
-- An annotation is an operator note attached to one AgentTraceEvent during deep
-- debugging. Deleting the event (or its run) cascades the annotation away; deleting
-- the author user nulls author_id but keeps the note.

CREATE TABLE IF NOT EXISTS agent_event_annotations (
    id         UUID PRIMARY KEY,
    event_id   UUID NOT NULL REFERENCES agent_trace_events (id) ON DELETE CASCADE,
    author_id  UUID REFERENCES users (id) ON DELETE SET NULL,
    body       TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_agent_event_annotations_event_id ON agent_event_annotations (event_id);
CREATE INDEX IF NOT EXISTS ix_agent_event_annotations_author_id ON agent_event_annotations (author_id);
