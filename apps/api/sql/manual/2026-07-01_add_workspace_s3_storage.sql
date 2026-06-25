-- Bring-your-own object storage per workspace (artifacts/files). All idempotent.
-- The secret access key is stored Fernet-encrypted in s3_secret_access_key_enc.
ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS s3_endpoint_url VARCHAR(500);
ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS s3_region VARCHAR(100);
ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS s3_bucket VARCHAR(255);
ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS s3_access_key_id VARCHAR(255);
ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS s3_secret_access_key_enc TEXT;
ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS s3_use_ssl BOOLEAN;
