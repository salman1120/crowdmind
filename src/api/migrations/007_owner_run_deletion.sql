ALTER POLICY runs_read_own ON private.runs USING ((SELECT auth.uid()) = user_id);
ALTER POLICY runs_update_own ON private.runs USING ((SELECT auth.uid()) = user_id);
ALTER POLICY reports_read_own ON private.reports USING (EXISTS (
    SELECT 1 FROM private.runs WHERE id = run_id AND user_id = (SELECT auth.uid())
));

ALTER TABLE private.runs DROP COLUMN expires_at;
ALTER TABLE private.reports DROP COLUMN content_expires_at;

ALTER TABLE private.youtube_category_cache ADD COLUMN created_at timestamptz;
UPDATE private.youtube_category_cache
SET created_at = expires_at - CASE WHEN comments = '[]'::jsonb THEN interval '5 minutes' ELSE interval '24 hours' END;
ALTER TABLE private.youtube_category_cache
    ALTER COLUMN created_at SET DEFAULT now(),
    ALTER COLUMN created_at SET NOT NULL,
    DROP COLUMN expires_at;
REVOKE ALL ON private.youtube_category_cache FROM PUBLIC, anon, authenticated;

DROP POLICY admissions_prune_own ON private.admissions;
CREATE INDEX admissions_cleanup_age ON private.admissions (admitted_at);
CREATE INDEX youtube_category_cache_cleanup_age ON private.youtube_category_cache (created_at);
CREATE INDEX reports_quote_cleanup_age ON private.reports (created_at)
    WHERE jsonb_path_exists(payload, '$.customers[*].citation.quote ? (@.type() == "string")');

GRANT DELETE ON private.runs TO authenticated;
CREATE POLICY runs_delete_own ON private.runs FOR DELETE TO authenticated
    USING ((SELECT auth.uid()) = user_id AND status IN ('succeeded', 'failed'));
