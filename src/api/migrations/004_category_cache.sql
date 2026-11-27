CREATE TABLE private.youtube_category_cache (
    cache_key text PRIMARY KEY,
    batch_id uuid NOT NULL,
    comments jsonb NOT NULL CHECK (jsonb_typeof(comments) = 'array'),
    expires_at timestamptz NOT NULL
);
CREATE INDEX youtube_category_cache_expiry
    ON private.youtube_category_cache (expires_at);
ALTER TABLE private.youtube_category_cache ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON private.youtube_category_cache FROM PUBLIC, anon, authenticated;
