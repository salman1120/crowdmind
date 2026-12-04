ALTER TABLE private.runs ADD COLUMN response_cache_key text;
CREATE INDEX runs_response_cache ON private.runs (user_id, response_cache_key, finished_at DESC)
    WHERE response_cache_key IS NOT NULL AND status = 'succeeded' AND simulation_kind = 'product';

ALTER TABLE private.youtube_category_cache
    ADD COLUMN semantic_scope text,
    ADD COLUMN indexed_category text,
    ADD COLUMN category_embedding double precision[];
CREATE INDEX category_cache_semantic_candidates ON private.youtube_category_cache (semantic_scope, created_at DESC)
    WHERE category_embedding IS NOT NULL;
