"""FIFO admission to live model work on the shared Redis instance."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import tuple_row

from src.api.core.rate_limit import (
    LIVE_QUEUE_KEY,
    LIVE_QUEUE_SECONDS,
    RateLimitUnavailable,
    UpstashRateLimiter,
)

LEASE_SECONDS = 120
POLL_SECONDS = 3
RENEW_SECONDS = 30
LEASE_KEY = "{crowdmind:live-run-budget:v1}:model-worker"

# Postgres supplies the currently eligible admissions and their original scores.
# All writes to the Redis model lease are atomic with the ownership check.
QUEUE = """
local run, owner, action = ARGV[1], ARGV[2], ARGV[3]
local lease_ms, waiting_ms = tonumber(ARGV[4]), tonumber(ARGV[5])
local active = redis.call('GET', KEYS[2])
if action == 'clear' then
    if active == owner then redis.call('DEL', KEYS[2]) end
    return 0
end
if action == 'fallback' then
    if active ~= owner then return 0 end
    return redis.call('SET', KEYS[3], '1', 'NX', 'PX', 86400000) and 1 or 0
end
if action == 'release' or action == 'park' then
    if active == owner then redis.call('DEL', KEYS[2]) end
    if action == 'release' and (not active or active == owner or string.sub(active, 1, #run + 1) ~= run .. ':') then redis.call('ZREM', KEYS[1], run) end
    return 0
end
if action == 'sync' then
    redis.call('DEL', KEYS[1])
    if #ARGV > 5 then
        redis.call('ZADD', KEYS[1], unpack(ARGV, 6))
        redis.call('PEXPIRE', KEYS[1], waiting_ms + lease_ms)
    end
end
if active == owner then
    redis.call('PEXPIRE', KEYS[2], lease_ms)
    return 1
end
if action == 'renew' then return 0 end
local rank = redis.call('ZRANK', KEYS[1], run)
if not rank then return 0 end
-- sync and claim_guarded are used with the Postgres advisory lock for this run.
local can_reclaim = active and string.sub(active, 1, #run + 1) == run .. ':'
    and (action == 'sync' or action == 'claim_guarded')
local available = not active or can_reclaim
if rank == 0 and available and (action == 'claim' or action == 'claim_guarded') then
    redis.call('SET', KEYS[2], owner, 'PX', lease_ms)
    return 1
end
return ((rank + 1) * 1000 + redis.call('ZCARD', KEYS[1])) * 10 + (available and 0 or 1)
"""


@dataclass(frozen=True)
class QueuePosition:
    """Queue position and estimated wait for an admitted live run."""
    position: int
    total: int
    estimated_wait_seconds: int

    def payload(self) -> dict[str, int]:
        """Return the public queue snapshot as integer fields."""
        return {"position": self.position, "total": self.total, "estimated_wait_seconds": self.estimated_wait_seconds}


# The same transaction that marks a queue expiry refunds its owner allowance.
# It deliberately leaves the shared rolling admission alone.
def expire_queued_runs(
    conn: psycopg.Connection[Any], user_id: UUID | None = None, *, run_id: UUID | None = None,
) -> int:
    """Remove expired entries from the Redis waiting set."""
    with conn.transaction(), conn.cursor(row_factory=tuple_row) as cursor:
        rows = cursor.execute("""
            UPDATE private.runs
            SET status = 'failed', failure_code = 'MODEL_BUSY',
                failure_message = 'The model queue is busy. Your run was refunded. Try again later.',
                retry_after_seconds = 60, finished_at = clock_timestamp(), queue_snapshot = NULL,
                provider_failure_code = 'MODEL_BUDGET_EXHAUSTED'
            WHERE status = 'queued'
                AND (queue_until <= clock_timestamp() OR (
                    queue_until IS NULL AND created_at + make_interval(secs => %s) <= clock_timestamp()
                    AND EXISTS (SELECT 1 FROM private.run_jobs AS job WHERE job.run_id = private.runs.id AND job.mode = 'live')
                ))
                AND (%s::uuid IS NULL OR user_id = %s)
                AND (%s::uuid IS NULL OR id = %s)
            RETURNING id
            """, (LIVE_QUEUE_SECONDS, user_id, user_id, run_id, run_id)).fetchall()
        if rows:
            cursor.execute("DELETE FROM private.admissions WHERE run_id = ANY(%s)", ([row[0] for row in rows],))
    return len(rows)


class LiveQueue:
    """Coordinate durable run order and exclusive model leases in Redis."""
    def command(self, run: UUID, owner: str, action: str, entries: Sequence[tuple[int, UUID]] = ()) -> int:
        """Apply the named queue operation for a run and lease owner."""
        url, token = UpstashRateLimiter.settings()
        return UpstashRateLimiter.eval_command(url, token, [
            "EVAL", QUEUE, 3, LIVE_QUEUE_KEY, LEASE_KEY, f"{{crowdmind:live-run-budget:v1}}:fallback:{run}",
            str(run), owner, action,
            LEASE_SECONDS * 1000, LIVE_QUEUE_SECONDS * 1000,
            *(field for score, run_id in entries for field in (score, str(run_id))),
        ], 2**53 - 1)

    def active_owner(self) -> tuple[UUID, str] | None:
        """Return the current model lease owner when the run holds it."""
        url, token = UpstashRateLimiter.settings()
        value = UpstashRateLimiter.command_result(url, token, ["GET", LEASE_KEY])
        if value is None:
            return None
        if isinstance(value, str) and ":" in value:
            try:
                return UUID(value.split(":", 1)[0]), value
            except ValueError:
                pass
        raise RateLimitUnavailable()

    @staticmethod
    def position(value: int) -> QueuePosition:
        """Return the run's position and wait estimate, or None when absent."""
        position, total = divmod(value // 10, 1000)
        # A slot ahead can use up to 85 seconds, plus a short budget-recovery delay.
        estimate = (position - 1) * 90 or (60 if value % 10 == 0 else 90)
        return QueuePosition(position, total, estimate)
