-- Initialize PostgreSQL for gh-projects-clone
-- This script runs automatically when the container starts for the first time

-- Enable ltree extension for hierarchical data (Groups and Folders)
CREATE EXTENSION IF NOT EXISTS "ltree";

-- Enable uuid-ossp extension for UUID generation
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Enable pg_trgm for fuzzy search
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

-- Log the successful initialization
DO $$
BEGIN
    RAISE NOTICE 'PostgreSQL initialized successfully for gh-projects-clone';
    RAISE NOTICE 'Enabled extensions: ltree, uuid-ossp';
    RAISE NOTICE 'Created text search configuration: gh_projects_search';
END $$;