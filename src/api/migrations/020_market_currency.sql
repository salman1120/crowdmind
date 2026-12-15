ALTER TABLE private.runs ADD COLUMN price_usd numeric(14,2) CHECK (price_usd > 0);

UPDATE private.runs AS run
SET price_usd = (job.input ->> 'price_usd')::numeric
FROM private.run_jobs AS job
WHERE job.run_id = run.id AND run.simulation_kind = 'product'
    AND job.input ->> 'market' = 'United States' AND (job.input ->> 'price_usd')::numeric > 0;

ALTER TABLE private.runs DROP CONSTRAINT runs_simulation_fields;
ALTER TABLE private.runs ADD CONSTRAINT runs_simulation_fields CHECK (
    (simulation_kind = 'product' AND description IS NOT NULL AND target_customer IS NOT NULL
        AND (price_inr IS NOT NULL OR price_usd IS NOT NULL))
    OR (simulation_kind = 'learners' AND description IS NULL AND target_customer IS NULL
        AND price_inr IS NULL AND price_usd IS NULL AND category_input IS NULL)
);
