ALTER TABLE private.runs ADD COLUMN prompt_hashes jsonb;
GRANT UPDATE (prompt_hashes) ON private.runs TO authenticated;
