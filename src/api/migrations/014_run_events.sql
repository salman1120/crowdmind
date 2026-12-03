CREATE TABLE private.run_events (
    run_id uuid NOT NULL REFERENCES private.runs(id) ON DELETE CASCADE,
    seq integer NOT NULL,
    event_key text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('progress', 'reaction', 'debate_turn')),
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, seq),
    UNIQUE (run_id, event_key)
);
CREATE INDEX run_events_created_idx ON private.run_events (created_at);
ALTER TABLE private.run_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE private.run_events FORCE ROW LEVEL SECURITY;
REVOKE ALL ON private.run_events FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT ON private.run_events TO authenticated;
CREATE POLICY run_events_read_own ON private.run_events FOR SELECT TO authenticated
    USING (EXISTS (SELECT 1 FROM private.runs WHERE id = run_id AND user_id = auth.uid()));
CREATE POLICY run_events_insert_own ON private.run_events FOR INSERT TO authenticated
    WITH CHECK (EXISTS (SELECT 1 FROM private.runs WHERE id = run_id AND user_id = auth.uid()));
CREATE POLICY run_events_admin ON private.run_events TO postgres USING (true) WITH CHECK (true);
