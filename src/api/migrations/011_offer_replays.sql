ALTER TABLE private.runs ADD COLUMN rerun_of uuid REFERENCES private.runs(id) ON DELETE SET NULL;
CREATE INDEX runs_rerun_of_idx ON private.runs (rerun_of) WHERE rerun_of IS NOT NULL;

CREATE TABLE private.offer_replays (
    run_id uuid PRIMARY KEY REFERENCES private.runs(id) ON DELETE CASCADE,
    captured_at timestamptz NOT NULL,
    evidence jsonb NOT NULL
);
CREATE INDEX offer_replays_captured_at_idx ON private.offer_replays (captured_at);
ALTER TABLE private.offer_replays ENABLE ROW LEVEL SECURITY;
ALTER TABLE private.offer_replays FORCE ROW LEVEL SECURITY;
REVOKE ALL ON private.offer_replays FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT ON private.offer_replays TO authenticated;
CREATE POLICY offer_replays_read_own ON private.offer_replays FOR SELECT TO authenticated
    USING (captured_at > statement_timestamp() - interval '24 hours'
           AND EXISTS (SELECT 1 FROM private.runs WHERE id = run_id AND user_id = auth.uid()));
CREATE POLICY offer_replays_insert_own ON private.offer_replays FOR INSERT TO authenticated
    WITH CHECK (EXISTS (SELECT 1 FROM private.runs WHERE id = run_id AND user_id = auth.uid()));
CREATE POLICY offer_replays_admin ON private.offer_replays TO postgres USING (true) WITH CHECK (true);
