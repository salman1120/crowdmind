ALTER TABLE private.runs
    ADD COLUMN queue_until timestamptz,
    ADD COLUMN queue_snapshot jsonb;
CREATE INDEX runs_queued_live_expiry ON private.runs (queue_until)
    WHERE status = 'queued' AND queue_until IS NOT NULL;
GRANT UPDATE (deadline_at, queue_snapshot) ON private.runs TO authenticated;
