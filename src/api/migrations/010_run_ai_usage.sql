ALTER TABLE private.runs ADD COLUMN ai_usage jsonb;
GRANT UPDATE (ai_usage) ON private.runs TO authenticated;
