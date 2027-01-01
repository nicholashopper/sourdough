-- 0002_oauth_agents.sql
-- BYO agent identities, built-in OAuth 2.1 + PKCE S256 + CIMD/DCR, and per-token rate buckets.

CREATE TABLE agent_identity (
  id            uuid NOT NULL DEFAULT gen_random_uuid(),
  workspace_id  uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  owner_user_id uuid NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
  name          text NOT NULL,
  role_slug     text,
  client_id     text,
  last_seen_at  timestamptz,
  revoked_at    timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, id),
  UNIQUE (workspace_id, name)
);

CREATE TABLE oauth_client (
  client_id                  text PRIMARY KEY,
  client_name                text NOT NULL,
  redirect_uris              text[] NOT NULL,
  token_endpoint_auth_method text NOT NULL DEFAULT 'none',
  source                     text NOT NULL CHECK (source IN ('cimd', 'dcr', 'static')),
  metadata_expires_at        timestamptz,
  created_at                 timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE oauth_grant (
  id            uuid NOT NULL DEFAULT gen_random_uuid(),
  workspace_id  uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  user_id       uuid NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
  agent_id      uuid NOT NULL,
  client_id     text NOT NULL REFERENCES oauth_client(client_id),
  scopes        text[] NOT NULL DEFAULT ARRAY['mcp']::text[],
  revoked_at    timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, id),
  FOREIGN KEY (workspace_id, agent_id)
    REFERENCES agent_identity(workspace_id, id) ON DELETE CASCADE
);

CREATE TABLE oauth_code (
  code_hash       text PRIMARY KEY,
  workspace_id    uuid NOT NULL,
  grant_id        uuid NOT NULL,
  redirect_uri    text NOT NULL,
  code_challenge  text NOT NULL,
  expires_at      timestamptz NOT NULL,
  consumed_at     timestamptz,
  FOREIGN KEY (workspace_id, grant_id)
    REFERENCES oauth_grant(workspace_id, id) ON DELETE CASCADE
);

CREATE TABLE api_token (
  token_hash    text PRIMARY KEY,
  workspace_id  uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  user_id       uuid NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
  agent_id      uuid,
  grant_id      uuid,
  scopes        text[] NOT NULL DEFAULT ARRAY['mcp']::text[],
  expires_at    timestamptz,
  revoked_at    timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (workspace_id, agent_id)
    REFERENCES agent_identity(workspace_id, id) ON DELETE CASCADE,
  FOREIGN KEY (workspace_id, grant_id)
    REFERENCES oauth_grant(workspace_id, id) ON DELETE CASCADE
);

CREATE TABLE oauth_refresh_token (
  token_hash    text PRIMARY KEY,
  workspace_id  uuid NOT NULL,
  grant_id      uuid NOT NULL,
  expires_at    timestamptz NOT NULL,
  rotated_at    timestamptz,
  revoked_at    timestamptz,
  FOREIGN KEY (workspace_id, grant_id)
    REFERENCES oauth_grant(workspace_id, id) ON DELETE CASCADE
);

CREATE TABLE rate_bucket (
  workspace_id  uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  token_key     text NOT NULL,
  window_start  timestamptz NOT NULL,
  hits          int NOT NULL DEFAULT 1,
  PRIMARY KEY (workspace_id, token_key, window_start)
);

CREATE TABLE auth_rate_bucket (
  bucket_key    text NOT NULL,
  window_start  timestamptz NOT NULL,
  hits          int NOT NULL DEFAULT 1,
  PRIMARY KEY (bucket_key, window_start)
);

ALTER TABLE agent_identity ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_identity FORCE ROW LEVEL SECURITY;
CREATE POLICY p_agent_identity ON agent_identity
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

ALTER TABLE oauth_grant ENABLE ROW LEVEL SECURITY;
ALTER TABLE oauth_grant FORCE ROW LEVEL SECURITY;
CREATE POLICY p_oauth_grant ON oauth_grant
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

ALTER TABLE oauth_code ENABLE ROW LEVEL SECURITY;
ALTER TABLE oauth_code FORCE ROW LEVEL SECURITY;
CREATE POLICY p_oauth_code ON oauth_code
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

ALTER TABLE oauth_refresh_token ENABLE ROW LEVEL SECURITY;
ALTER TABLE oauth_refresh_token FORCE ROW LEVEL SECURITY;
CREATE POLICY p_oauth_refresh_token ON oauth_refresh_token
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

ALTER TABLE rate_bucket ENABLE ROW LEVEL SECURITY;
ALTER TABLE rate_bucket FORCE ROW LEVEL SECURITY;
CREATE POLICY p_rate_bucket ON rate_bucket
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

GRANT SELECT, INSERT, UPDATE, DELETE ON agent_identity TO sourdough_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON oauth_grant TO sourdough_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON rate_bucket TO sourdough_app;
