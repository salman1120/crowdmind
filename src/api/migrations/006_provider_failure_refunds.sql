ALTER TABLE private.runs ADD COLUMN retry_after_seconds integer;
GRANT UPDATE (retry_after_seconds) ON private.runs TO authenticated;

CREATE POLICY admissions_refund_provider_failure ON private.admissions FOR DELETE TO authenticated
    USING ((SELECT auth.uid()) = user_id AND EXISTS (
        SELECT 1 FROM private.runs AS r
        WHERE r.id = admissions.run_id AND r.user_id = admissions.user_id
            AND r.status = 'failed' AND r.failure_code IN ('MODEL_BUSY', 'PROVIDER_UNAVAILABLE')
    ));
