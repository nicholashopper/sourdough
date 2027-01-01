-- 0003_actions_policy.sql
-- Configurable authority action queue, multi-human quorum approvals, hash binding, and leases.

CREATE TABLE action_item (
  id                  uuid NOT NULL DEFAULT gen_random_uuid(),
  workspace_id        uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  kind                text NOT NULL,
  status              text NOT NULL CHECK (status IN (
                        'pending', 'approved', 'executing', 'completed',
                        'failed', 'rejected', 'stale', 'cancelled', 'uncertain'
                      )),
  authority_mode      text NOT NULL CHECK (authority_mode IN ('auto', 'rule_escalated', 'approve', 'quorum')),
  required_approvals  int NOT NULL DEFAULT 1 CHECK (required_approvals >= 1),
  title               text NOT NULL,
  payload             jsonb NOT NULL,
  bound_hash          text NOT NULL,
  approved_hash       text,
  policy_gen          bigint NOT NULL,
  correlation_keys    text[] NOT NULL DEFAULT ARRAY[]::text[],
  decision_trace      jsonb,
  created_by_kind     text NOT NULL CHECK (created_by_kind IN ('human', 'agent', 'system')),
  created_by_name     text NOT NULL,
  owner_user_id       uuid REFERENCES user_account(id) ON DELETE SET NULL,
  undo_until          timestamptz,
  claim_token         uuid,
  claim_expires_at    timestamptz,
  delivery_uncertain  boolean NOT NULL DEFAULT false,
  result              jsonb,
  error_detail        text,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, id)
);

CREATE INDEX idx_action_item_queue ON action_item (workspace_id, status, created_at);
CREATE INDEX idx_action_item_corr ON action_item USING GIN (correlation_keys);

CREATE TABLE action_approval (
  workspace_id  uuid NOT NULL,
  action_id     uuid NOT NULL,
  user_id       uuid NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
  approved_hash text NOT NULL,
  decision      text NOT NULL CHECK (decision IN ('approve', 'reject')),
  note          text,
  decided_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, action_id, user_id),
  FOREIGN KEY (workspace_id, action_id)
    REFERENCES action_item(workspace_id, id) ON DELETE CASCADE
);

ALTER TABLE action_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE action_item FORCE ROW LEVEL SECURITY;
CREATE POLICY p_action_item ON action_item
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

ALTER TABLE action_approval ENABLE ROW LEVEL SECURITY;
ALTER TABLE action_approval FORCE ROW LEVEL SECURITY;
CREATE POLICY p_action_approval ON action_approval
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

GRANT SELECT, INSERT, UPDATE, DELETE ON action_item TO sourdough_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON action_approval TO sourdough_app;
