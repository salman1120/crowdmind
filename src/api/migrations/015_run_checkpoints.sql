CREATE TABLE private.run_jobs (
    run_id uuid PRIMARY KEY REFERENCES private.runs(id) ON DELETE CASCADE,
    mode text NOT NULL CHECK (mode IN ('mock', 'live')),
    input jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE private.run_checkpoints (
    run_id uuid NOT NULL REFERENCES private.runs(id) ON DELETE CASCADE,
    seq bigint GENERATED ALWAYS AS IDENTITY,
    codec text NOT NULL,
    data bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, seq)
);
CREATE INDEX run_checkpoints_created_at_idx ON private.run_checkpoints (created_at);
ALTER TABLE private.run_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE private.run_jobs FORCE ROW LEVEL SECURITY;
ALTER TABLE private.run_checkpoints ENABLE ROW LEVEL SECURITY;
ALTER TABLE private.run_checkpoints FORCE ROW LEVEL SECURITY;
REVOKE ALL ON private.run_jobs, private.run_checkpoints FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT ON private.run_jobs, private.run_checkpoints TO authenticated;
CREATE POLICY jobs_owner_read ON private.run_jobs FOR SELECT TO authenticated
    USING (EXISTS (SELECT 1 FROM private.runs WHERE id = run_id AND user_id = auth.uid()));
CREATE POLICY jobs_owner_insert ON private.run_jobs FOR INSERT TO authenticated
    WITH CHECK (EXISTS (SELECT 1 FROM private.runs WHERE id = run_id AND user_id = auth.uid()));
CREATE POLICY checkpoints_owner_read ON private.run_checkpoints FOR SELECT TO authenticated
    USING (EXISTS (SELECT 1 FROM private.runs WHERE id = run_id AND user_id = auth.uid()));
CREATE POLICY checkpoints_owner_insert ON private.run_checkpoints FOR INSERT TO authenticated
    WITH CHECK (EXISTS (SELECT 1 FROM private.runs WHERE id = run_id AND user_id = auth.uid()));
CREATE POLICY jobs_admin ON private.run_jobs TO postgres USING (true) WITH CHECK (true);
CREATE POLICY checkpoints_admin ON private.run_checkpoints TO postgres USING (true) WITH CHECK (true);

CREATE FUNCTION private.clear_finished_checkpoints() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
    DELETE FROM private.run_checkpoints WHERE run_id = NEW.id;
    DELETE FROM private.run_jobs WHERE run_id = NEW.id;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION private.clear_finished_checkpoints() FROM PUBLIC, anon, authenticated;
CREATE TRIGGER clear_finished_checkpoints AFTER UPDATE OF status ON private.runs
FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status AND NEW.status IN ('succeeded', 'failed'))
EXECUTE FUNCTION private.clear_finished_checkpoints();
