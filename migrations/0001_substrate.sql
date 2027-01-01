-- 0001_substrate.sql
-- Multi-actor workspace substrate, settings, invites, and append-only audit log.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sourdough_app') THEN
    CREATE ROLE sourdough_app NOLOGIN NOBYPASSRLS;
  END IF;
  EXECUTE format('GRANT USAGE ON SCHEMA %I TO sourdough_app', current_schema());
END $$;

CREATE OR REPLACE FUNCTION app_workspace_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
  SELECT NULLIF(current_setting('app.workspace_id', true), '')::uuid
$$;

CREATE OR REPLACE FUNCTION app_user_id() RETURNS uuid
LANGUAGE sql STABLE AS $$
  SELECT NULLIF(current_setting('app.user_id', true), '')::uuid
$$;

CREATE TABLE workspace (
  id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug                   text NOT NULL UNIQUE,
  name                   text NOT NULL,
  paused                 boolean NOT NULL DEFAULT false,
  policy_gen             bigint NOT NULL DEFAULT 1,
  default_authority_mode text NOT NULL DEFAULT 'rule_escalated'
                         CHECK (default_authority_mode IN ('auto', 'rule_escalated', 'approve', 'quorum')),
  review_everything      boolean NOT NULL DEFAULT false,
  decision_provider      text NOT NULL DEFAULT 'none',
  settings               jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at             timestamptz NOT NULL DEFAULT now(),
  updated_at             timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE user_account (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email         text UNIQUE,
  display_name  text NOT NULL,
  passcode_hash text,
  oidc_sub      text UNIQUE,
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE workspace_member (
  workspace_id  uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  user_id       uuid NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
  role          text NOT NULL CHECK (role IN ('owner', 'admin', 'member', 'guest')),
  joined_at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, user_id)
);

CREATE TABLE workspace_invite (
  id            uuid NOT NULL DEFAULT gen_random_uuid(),
  workspace_id  uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  token_hash    text NOT NULL UNIQUE,
  role          text NOT NULL CHECK (role IN ('admin', 'member', 'guest')),
  created_by    uuid NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
  expires_at    timestamptz NOT NULL,
  redeemed_by   uuid REFERENCES user_account(id) ON DELETE SET NULL,
  redeemed_at   timestamptz,
  PRIMARY KEY (workspace_id, id)
);

CREATE TABLE audit_log (
  id              bigserial PRIMARY KEY,
  workspace_id    uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  actor_kind      text NOT NULL CHECK (actor_kind IN ('human', 'agent', 'system')),
  actor_name      text NOT NULL,
  user_id         uuid REFERENCES user_account(id) ON DELETE SET NULL,
  authority       text NOT NULL CHECK (authority IN ('direct', 'policy_auto', 'human', 'quorum', 'system')),
  event_type      text NOT NULL,
  target_table    text,
  target_id       uuid,
  request_id      text,
  decision_trace  jsonb,
  payload         jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX idx_audit_log_ws_created ON audit_log (workspace_id, created_at DESC);

ALTER TABLE workspace ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace FORCE ROW LEVEL SECURITY;
CREATE POLICY p_workspace ON workspace
  USING (id = app_workspace_id())
  WITH CHECK (id = app_workspace_id());

ALTER TABLE workspace_member ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_member FORCE ROW LEVEL SECURITY;
CREATE POLICY p_workspace_member ON workspace_member
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

ALTER TABLE workspace_invite ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_invite FORCE ROW LEVEL SECURITY;
CREATE POLICY p_workspace_invite ON workspace_invite
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_log FORCE ROW LEVEL SECURITY;
CREATE POLICY p_audit_log ON audit_log
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

ALTER TABLE user_account ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_account FORCE ROW LEVEL SECURITY;
CREATE POLICY p_user_account_read ON user_account FOR SELECT
  USING (
    EXISTS (
      SELECT 1 FROM workspace_member m
      WHERE m.user_id = user_account.id
        AND m.workspace_id = app_workspace_id()
    )
  );

GRANT SELECT, UPDATE ON workspace TO sourdough_app;
GRANT SELECT ON user_account TO sourdough_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON workspace_member TO sourdough_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON workspace_invite TO sourdough_app;
GRANT SELECT, INSERT ON audit_log TO sourdough_app;
GRANT USAGE, SELECT ON SEQUENCE audit_log_id_seq TO sourdough_app;
