ALTER TABLE private.runs
    ADD COLUMN progress smallint NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    ADD COLUMN failure_message text;

UPDATE private.runs SET progress = 100 WHERE status = 'succeeded';

GRANT UPDATE (status, current_step, started_at, finished_at, progress, failure_code, failure_message)
    ON private.runs TO authenticated;
CREATE POLICY runs_update_own ON private.runs FOR UPDATE TO authenticated
    USING ((SELECT auth.uid()) = user_id AND expires_at > now())
    WITH CHECK ((SELECT auth.uid()) = user_id);

CREATE TABLE private.admissions (
    run_id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    admitted_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX admissions_user_window ON private.admissions (user_id, admitted_at);
ALTER TABLE private.admissions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON private.admissions FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, DELETE ON private.admissions TO authenticated;
CREATE POLICY admissions_read_own ON private.admissions FOR SELECT TO authenticated
    USING ((SELECT auth.uid()) = user_id);
CREATE POLICY admissions_insert_own ON private.admissions FOR INSERT TO authenticated
    WITH CHECK ((SELECT auth.uid()) = user_id);
CREATE POLICY admissions_prune_own ON private.admissions FOR DELETE TO authenticated
    USING ((SELECT auth.uid()) = user_id AND admitted_at <= clock_timestamp() - interval '1 hour');
