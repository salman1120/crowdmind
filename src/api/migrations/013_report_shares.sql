CREATE TABLE private.report_shares (
    run_id uuid PRIMARY KEY REFERENCES private.runs(id) ON DELETE CASCADE,
    nonce uuid NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX report_shares_expiry_idx ON private.report_shares (expires_at);
ALTER TABLE private.report_shares ENABLE ROW LEVEL SECURITY;
ALTER TABLE private.report_shares FORCE ROW LEVEL SECURITY;
REVOKE ALL ON private.report_shares FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON private.report_shares TO authenticated;
CREATE POLICY report_shares_owner ON private.report_shares TO authenticated
    USING (EXISTS (SELECT 1 FROM private.runs WHERE id = run_id AND user_id = auth.uid()))
    WITH CHECK (EXISTS (SELECT 1 FROM private.runs WHERE id = run_id AND user_id = auth.uid()));
CREATE POLICY report_shares_admin ON private.report_shares TO postgres USING (true) WITH CHECK (true);
