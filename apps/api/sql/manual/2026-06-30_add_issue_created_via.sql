-- Track how an issue was created: 'agent' (via an X-API-Key / MCP call) or 'human' (web JWT).
-- Idempotent; applied by provision.py on every deploy.
ALTER TABLE issues ADD COLUMN IF NOT EXISTS created_via VARCHAR(16);
