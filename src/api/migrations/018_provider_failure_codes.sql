ALTER TABLE private.runs
    ADD COLUMN provider_failure_code text CHECK (provider_failure_code IN (
        'MODEL_BAD_REQUEST', 'MODEL_AUTH_FAILED', 'MODEL_KEY_EXPIRED', 'MODEL_FORBIDDEN',
        'MODEL_NOT_FOUND', 'MODEL_RATE_LIMIT', 'MODEL_SERVICE_UNAVAILABLE', 'MODEL_REQUEST_FAILED',
        'MODEL_REQUEST_TOO_LARGE', 'MODEL_BUDGET_EXHAUSTED', 'MODEL_BUDGET_UNAVAILABLE', 'MODEL_TIMEOUT'
    )),
    ADD COLUMN provider_capacity_code text CHECK (
        provider_capacity_code IN ('MODEL_RATE_LIMIT', 'MODEL_BUDGET_EXHAUSTED')
    );

GRANT UPDATE (provider_failure_code, provider_capacity_code) ON private.runs TO authenticated;
