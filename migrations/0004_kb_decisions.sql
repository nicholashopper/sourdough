-- 0004_kb_decisions.sql
-- Shared/private knowledge base (tsvector full-text default) and System-1 decision cache.

CREATE TABLE kb_item (
  id              uuid NOT NULL DEFAULT gen_random_uuid(),
  workspace_id    uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  owner_user_id   uuid REFERENCES user_account(id) ON DELETE CASCADE,
  visibility      text NOT NULL DEFAULT 'workspace' CHECK (visibility IN ('workspace', 'private')),
  kind            text NOT NULL DEFAULT 'fact',
  title           text NOT NULL,
  body            text NOT NULL,
  tags            text[] NOT NULL DEFAULT ARRAY[]::text[],
  meta            jsonb NOT NULL DEFAULT '{}'::jsonb,
  status          text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'confirmed', 'dismissed')),
  search_tsv      tsvector GENERATED ALWAYS AS (
                    setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
                    setweight(to_tsvector('english', coalesce(body, '')), 'B')
                  ) STORED,
  confirmed_by    uuid REFERENCES user_account(id) ON DELETE SET NULL,
  confirmed_at    timestamptz,
  used_count      int NOT NULL DEFAULT 0,
  created_by      text NOT NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, id)
);

CREATE INDEX idx_kb_item_tsv ON kb_item USING GIN (search_tsv);

ALTER TABLE kb_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE kb_item FORCE ROW LEVEL SECURITY;
CREATE POLICY p_kb_item_select ON kb_item FOR SELECT
  USING (
    workspace_id = app_workspace_id()
    AND (visibility = 'workspace' OR owner_user_id = app_user_id())
  );
CREATE POLICY p_kb_item_write ON kb_item FOR ALL
  USING (
    workspace_id = app_workspace_id()
    AND (visibility = 'workspace' OR owner_user_id = app_user_id())
  )
  WITH CHECK (
    workspace_id = app_workspace_id()
    AND (visibility = 'workspace' OR owner_user_id = app_user_id())
  );

CREATE TABLE decision_cache (
  workspace_id    uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  content_sha256  text NOT NULL,
  prompt_hash     text NOT NULL,
  provider        text NOT NULL,
  model           text NOT NULL,
  result          jsonb NOT NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, content_sha256, prompt_hash, provider, model)
);

ALTER TABLE decision_cache ENABLE ROW LEVEL SECURITY;
ALTER TABLE decision_cache FORCE ROW LEVEL SECURITY;
CREATE POLICY p_decision_cache ON decision_cache
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

GRANT SELECT, INSERT, UPDATE, DELETE ON kb_item TO sourdough_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON decision_cache TO sourdough_app;
