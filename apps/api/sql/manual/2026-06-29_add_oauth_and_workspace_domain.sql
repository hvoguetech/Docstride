-- Multi-tenancy by email domain + Google OAuth login.
-- One tenant = one workspace, keyed by the workspace's email domain.

-- Workspace is owned by a domain (NULL = legacy/personal, multiple NULLs allowed).
ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS domain VARCHAR(255);
CREATE UNIQUE INDEX IF NOT EXISTS uq_workspaces_domain ON workspaces (domain) WHERE domain IS NOT NULL;

-- Users may authenticate via Google (OAuth); password becomes optional.
ALTER TABLE users ADD COLUMN IF NOT EXISTS google_id VARCHAR(255);
ALTER TABLE users ADD COLUMN IF NOT EXISTS oauth_provider VARCHAR(50);
CREATE UNIQUE INDEX IF NOT EXISTS uq_users_google_id ON users (google_id) WHERE google_id IS NOT NULL;
ALTER TABLE users ALTER COLUMN password_hash DROP NOT NULL;
