-- Close memory (services/finance_agents/close/memory/): what a controller decided in earlier closes, per organization
-- and entity. Evidence and labels only; nothing here is ever read to decide an entry, an amount or an approval.
-- Every query in close/memory/store.py filters on org_id; the primary key starts with it.
CREATE TABLE IF NOT EXISTS close_memory (
  org_id uuid NOT NULL REFERENCES orgs(id) ON DELETE CASCADE,
  entity text NOT NULL,
  namespace text NOT NULL CHECK (namespace IN ('rejection','approval','explanation')),
  key text NOT NULL,                                -- pattern|period|entry id (explanation: account|period)
  value jsonb NOT NULL,
  written_by text NOT NULL,                         -- the controller whose decision this is
  written_at timestamptz NOT NULL DEFAULT now(),
  thread_id text NOT NULL,
  agent_version text NOT NULL,                      -- finance_agents.close.CLOSE_AGENT_VERSION
  PRIMARY KEY (org_id, entity, namespace, key)
);
