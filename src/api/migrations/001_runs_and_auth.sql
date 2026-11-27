CREATE SCHEMA IF NOT EXISTS private;
GRANT USAGE ON SCHEMA private TO authenticated, supabase_auth_admin;

CREATE TYPE private.run_status AS ENUM ('queued', 'running', 'succeeded', 'failed');
CREATE TYPE private.run_step AS ENUM
    ('research', 'personas', 'initial_votes', 'debate', 'final_votes', 'report');

CREATE TABLE private.runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    idea_name text NOT NULL CHECK (char_length(idea_name) BETWEEN 1 AND 500),
    description text NOT NULL CHECK (char_length(description) BETWEEN 1 AND 500),
    target_customer text NOT NULL CHECK (char_length(target_customer) BETWEEN 1 AND 500),
    price_inr numeric(14,2) NOT NULL CHECK (price_inr > 0),
    category_input text CHECK (char_length(category_input) <= 500),
    resolved_category text,
    status private.run_status NOT NULL DEFAULT 'queued',
    current_step private.run_step,
    failure_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    deadline_at timestamptz NOT NULL DEFAULT (now() + interval '85 seconds'),
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '30 days')
);
CREATE INDEX runs_owner_history ON private.runs (user_id, created_at DESC, id DESC);
CREATE INDEX runs_active_deadline ON private.runs (deadline_at) WHERE status IN ('queued', 'running');

CREATE TABLE private.reports (
    run_id uuid PRIMARY KEY REFERENCES private.runs(id) ON DELETE CASCADE,
    payload jsonb NOT NULL,
    schema_version smallint NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    content_expires_at timestamptz NOT NULL DEFAULT (now() + interval '30 days'),
    source_batch_id uuid
);

ALTER TABLE private.runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE private.runs FORCE ROW LEVEL SECURITY;
ALTER TABLE private.reports ENABLE ROW LEVEL SECURITY;
ALTER TABLE private.reports FORCE ROW LEVEL SECURITY;

REVOKE ALL ON private.runs, private.reports FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT ON private.runs, private.reports TO authenticated;

CREATE POLICY runs_read_own ON private.runs FOR SELECT TO authenticated
    USING ((SELECT auth.uid()) = user_id AND expires_at > now());
CREATE POLICY runs_insert_own ON private.runs FOR INSERT TO authenticated
    WITH CHECK ((SELECT auth.uid()) = user_id);
CREATE POLICY reports_read_own ON private.reports FOR SELECT TO authenticated
    USING (content_expires_at > now() AND EXISTS (
        SELECT 1 FROM private.runs WHERE id = run_id AND user_id = (SELECT auth.uid())
    ));
CREATE POLICY reports_insert_own ON private.reports FOR INSERT TO authenticated
    WITH CHECK (EXISTS (
        SELECT 1 FROM private.runs WHERE id = run_id AND user_id = (SELECT auth.uid())
    ));

CREATE TABLE private.disposable_email_domains (domain text PRIMARY KEY);
ALTER TABLE private.disposable_email_domains ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON private.disposable_email_domains FROM PUBLIC, anon, authenticated;

CREATE FUNCTION private.is_disposable_email(email text) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = ''
AS $$
    WITH parts AS (
        SELECT pg_catalog.string_to_array(
            pg_catalog.rtrim(pg_catalog.lower(pg_catalog.split_part(email, '@', -1)), '.'), '.'
        ) AS labels
    )
    SELECT EXISTS (
        SELECT 1
        FROM parts CROSS JOIN LATERAL pg_catalog.generate_subscripts(labels, 1) AS suffix(i)
        JOIN private.disposable_email_domains AS blocked
            ON blocked.domain = pg_catalog.array_to_string(labels[suffix.i:], '.')
    );
$$;
REVOKE ALL ON FUNCTION private.is_disposable_email(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.is_disposable_email(text) TO authenticated, supabase_auth_admin;

CREATE FUNCTION private.before_user_created(event jsonb) RETURNS jsonb
    LANGUAGE sql STABLE SET search_path = ''
AS $$
    SELECT CASE WHEN private.is_disposable_email(event #>> '{user,email}') THEN
        '{"error":{"http_code":403,"message":"Use a non-disposable email address to continue."}}'::jsonb
    ELSE '{}'::jsonb END;
$$;
REVOKE ALL ON FUNCTION private.before_user_created(jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION private.before_user_created(jsonb) TO supabase_auth_admin;
