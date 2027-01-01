-- 0100_example_notes.sql
-- Minimal deletable reference domain slice proving direct audited CRUD + gated actions.

CREATE TABLE workspace_note (
  id              uuid NOT NULL DEFAULT gen_random_uuid(),
  workspace_id    uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  title           text NOT NULL,
  body            text NOT NULL DEFAULT '',
  tags            text[] NOT NULL DEFAULT ARRAY[]::text[],
  pinned          boolean NOT NULL DEFAULT false,
  created_by_kind text NOT NULL CHECK (created_by_kind IN ('human', 'agent', 'system')),
  created_by_name text NOT NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, id)
);

CREATE TABLE note_dispatch (
  id              uuid NOT NULL DEFAULT gen_random_uuid(),
  workspace_id    uuid NOT NULL REFERENCES workspace(id) ON DELETE CASCADE,
  note_id         uuid NOT NULL,
  recipient       text NOT NULL,
  summary         text NOT NULL,
  dispatched_by   text NOT NULL,
  dispatched_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, id),
  FOREIGN KEY (workspace_id, note_id)
    REFERENCES workspace_note(workspace_id, id) ON DELETE CASCADE
);

ALTER TABLE workspace_note ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_note FORCE ROW LEVEL SECURITY;
CREATE POLICY p_workspace_note ON workspace_note
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

ALTER TABLE note_dispatch ENABLE ROW LEVEL SECURITY;
ALTER TABLE note_dispatch FORCE ROW LEVEL SECURITY;
CREATE POLICY p_note_dispatch ON note_dispatch
  USING (workspace_id = app_workspace_id())
  WITH CHECK (workspace_id = app_workspace_id());

GRANT SELECT, INSERT, UPDATE, DELETE ON workspace_note TO sourdough_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON note_dispatch TO sourdough_app;
