-- WP-03 / F-A06 / REQ-006: user invitations carrying the grants to apply on acceptance.
CREATE TABLE IF NOT EXISTS ws.invitation (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id UUID NOT NULL REFERENCES ws.workspace(id),
  email CITEXT NOT NULL,
  role_name TEXT NOT NULL DEFAULT 'member' CHECK (length(role_name) BETWEEN 1 AND 64),
  grants JSONB NOT NULL DEFAULT '[]'::jsonb,
  token_hash TEXT NOT NULL UNIQUE,
  invited_by UUID REFERENCES ws."user"(id),
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','accepted','revoked','expired')),
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  accepted_at timestamptz,
  accepted_user_id UUID REFERENCES ws."user"(id),
  revision BIGINT NOT NULL DEFAULT 1,
  CHECK (expires_at > created_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_invitation_pending_email
  ON ws.invitation(workspace_id, email) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS ix_invitation_workspace ON ws.invitation(workspace_id, created_at DESC);

GRANT SELECT, INSERT, UPDATE ON ws.invitation TO app_rw;
-- No DELETE: invitations are evidence of an access grant and stay for the audit trail.
-- Grants are editable (SCR-115 role matrix save replaces them); workspace RLS still
-- confines any DELETE to the signed-in workspace.
GRANT DELETE ON ws.permission_scope TO app_rw;

ALTER TABLE ws.invitation ENABLE ROW LEVEL SECURITY;
ALTER TABLE ws.invitation FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid='ws.invitation'::regclass
                 AND polname='workspace_isolation') THEN
    -- The acceptance flow holds no session, so it reaches its own row only by proving
    -- possession of the invitation token; inserts still require the workspace context.
    CREATE POLICY workspace_isolation ON ws.invitation TO app_rw USING
      (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid
       OR token_hash = NULLIF(current_setting('app.invitation_lookup', true), ''))
      WITH CHECK (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid);
  END IF;
END $$;
