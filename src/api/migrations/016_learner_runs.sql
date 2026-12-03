ALTER TABLE private.runs ADD COLUMN simulation_kind text NOT NULL DEFAULT 'product';
ALTER TABLE private.runs ALTER COLUMN description DROP NOT NULL;
ALTER TABLE private.runs ALTER COLUMN target_customer DROP NOT NULL;
ALTER TABLE private.runs ALTER COLUMN price_inr DROP NOT NULL;
ALTER TABLE private.runs ADD CONSTRAINT runs_simulation_fields CHECK (
    (simulation_kind = 'product' AND description IS NOT NULL AND target_customer IS NOT NULL AND price_inr IS NOT NULL)
    OR (simulation_kind = 'learners' AND description IS NULL AND target_customer IS NULL
        AND price_inr IS NULL AND category_input IS NULL)
);
