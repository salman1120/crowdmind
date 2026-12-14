#!/bin/sh
# Start the Crowd Mind API from the repository root for Render or a container.
set -eu
exec python -m uvicorn src.api.main:app --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log
