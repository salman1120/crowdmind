"""Enforce owner, public, and shared model admission limits."""

import hashlib
import hmac
import json
import os
from urllib.request import Request, urlopen
from uuid import UUID

from src.api.observability.telemetry import timed_step
from src.api.schemas.quota import RunQuota

RUN_LIMIT = 3
WINDOW_MS = 3_600_000
LIVE_RUN_LIMIT = 20
LIVE_WINDOW_MS = 24 * WINDOW_MS
LIVE_QUEUE_SECONDS = 480
LIVE_RUN_KEY = "crowdmind:live-run-budget:v1"
LIVE_QUEUE_KEY = "{crowdmind:live-run-budget:v1}:waiting"
DELETE_LIMIT = 10
DELETE_WINDOW_SECONDS = 60

CHECK_DELETE = f"""
local count = tonumber(redis.call('GET', KEYS[1]) or '0')
if count >= {DELETE_LIMIT} then return math.max(1, redis.call('TTL', KEYS[1])) end
if redis.call('INCR', KEYS[1]) == 1 then redis.call('EXPIRE', KEYS[1], {DELETE_WINDOW_SECONDS}) end
return 0
"""




def summarize_quota(now_ms: int, used: int, oldest_ms: int | None) -> RunQuota:
    """Build a rolling quota snapshot from the admission count and oldest timestamp."""
    return RunQuota(
        limit=RUN_LIMIT,
        remaining=max(0, RUN_LIMIT - used),
        next_slot_in_seconds=(max(1, (oldest_ms + WINDOW_MS - now_ms + 999) // 1000)
                              if oldest_ms is not None else None),
    )


# The caller holds a per-user Postgres transaction lock. Rebuild from committed
# admissions so Redis eviction or a failed DB commit cannot alter the allowance.
CHECK_WINDOW = f"""
redis.call('DEL', KEYS[1])
local now = tonumber(ARGV[1])
for i = 2, #ARGV, 2 do
    redis.call('ZADD', KEYS[1], ARGV[i+1], ARGV[i])
end
redis.call('PEXPIRE', KEYS[1], {WINDOW_MS})
local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
if redis.call('ZCARD', KEYS[1]) < {RUN_LIMIT} then return 0 end
return math.max(1, math.ceil((tonumber(oldest[2]) + {WINDOW_MS} - now) / 1000))
"""

RESERVE_LIVE_RUN = f"""
local now = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - {LIVE_WINDOW_MS})
if redis.call('ZCARD', KEYS[1]) >= {LIVE_RUN_LIMIT} then
    local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
    return math.max(1, math.ceil((tonumber(oldest[2]) + {LIVE_WINDOW_MS} - now) / 1000))
end
redis.call('ZADD', KEYS[1], now, ARGV[2])
redis.call('PEXPIRE', KEYS[1], {LIVE_WINDOW_MS})
local time = redis.call('TIME')
local order = tonumber(time[1]) * 1000000 + tonumber(time[2])
redis.call('ZADD', KEYS[2], 'NX', order, ARGV[2])
redis.call('PEXPIRE', KEYS[2], {LIVE_QUEUE_SECONDS * 1000 + 120_000})
return 0
"""


LIVE_HEADROOM = f"""
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
local recent = redis.call('ZCOUNT', KEYS[1], '(' .. (now - {LIVE_WINDOW_MS}), '+inf')
return math.max(0, {LIVE_RUN_LIMIT} - recent)
"""


class RateLimitUnavailable(Exception):
    """Raised when admission state or the Redis rate limiter is unavailable."""
    pass


class UserRateLimited(Exception):
    """Raised with the seconds until the next user request can be admitted."""
    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after


class ProviderBudgetExhausted(UserRateLimited):
    """Raised when the shared rolling live admission budget is exhausted."""
    pass


class UpstashRateLimiter:
    """Enforce user, live admission, share, and delete limits using Redis."""
    @staticmethod
    def settings() -> tuple[str, str]:
        """Return the Upstash endpoint and token or raise RateLimitUnavailable."""
        url = os.environ.get("UPSTASH_REDIS_REST_URL", "").rstrip("/")
        token = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")
        if not url.startswith("https://") or not token:
            raise RateLimitUnavailable()
        return url, token

    @timed_step("provider.upstash.admission")
    def check(self, user_id: UUID, now_ms: int, admissions: list[tuple[UUID, int]]) -> None:
        """Validate the user's current rolling admissions, raising when the limit is reached."""
        url, token = self.settings()
        user_key = hmac.new(token.encode(), user_id.bytes, hashlib.sha256).hexdigest()
        command: list[str | int] = ["EVAL", CHECK_WINDOW, 1, f"crowdmind:admissions:{user_key}", now_ms]
        for run_id, admitted_ms in admissions:
            command.extend((str(run_id), admitted_ms))
        retry_after = self.eval_command(url, token, command, WINDOW_MS // 1000)
        if retry_after:
            raise UserRateLimited(retry_after)

    @timed_step("provider.upstash.live_budget")
    def reserve_live_run(self, run_id: UUID, now_ms: int) -> None:
        """Reserve the run in the shared live budget or raise ProviderBudgetExhausted."""
        url, token = self.settings()
        command: list[str | int] = ["EVAL", RESERVE_LIVE_RUN, 2, LIVE_RUN_KEY, LIVE_QUEUE_KEY, now_ms, str(run_id)]
        retry_after = self.eval_command(url, token, command, LIVE_WINDOW_MS // 1000)
        if retry_after:
            raise ProviderBudgetExhausted(retry_after)

    @classmethod
    def live_headroom(cls) -> int:
        """Return the number of live admissions still available."""
        url, token = cls.settings()
        return cls.eval_command(url, token, ["EVAL", LIVE_HEADROOM, 1, LIVE_RUN_KEY], LIVE_RUN_LIMIT)

    @timed_step("provider.upstash.run_deletion")
    def check_delete(self, user_id: UUID) -> None:
        """Rate-limit run deletion for the given owner UUID."""
        url, token = self.settings()
        user_key = hmac.new(token.encode(), user_id.bytes, hashlib.sha256).hexdigest()
        retry_after = self.eval_command(
            url, token, ["EVAL", CHECK_DELETE, 1, f"crowdmind:delete:{user_key}"], DELETE_WINDOW_SECONDS,
        )
        if retry_after:
            raise UserRateLimited(retry_after)

    def check_share(self, identity: str, *, public: bool) -> None:
        """Rate-limit share requests for the supplied owner or public caller identity."""
        url, token = self.settings()
        scope = "read" if public else "manage"
        digest = hmac.new(token.encode(), identity.encode(), hashlib.sha256).hexdigest()
        wait = self.eval_command(url, token, [
            "EVAL", CHECK_DELETE, 1, f"crowdmind:share:{scope}:{digest}",
        ], DELETE_WINDOW_SECONDS)
        if wait:
            raise UserRateLimited(wait)

    @staticmethod
    def eval_command(url: str, token: str, command: list[str | int], max_wait: int) -> int:
        """Execute a bounded Upstash operation and return its integer result."""
        result = UpstashRateLimiter.command_result(url, token, command)
        if type(result) is not int or not 0 <= result <= max_wait:
            raise RateLimitUnavailable()
        return result

    @staticmethod
    def command_result(url: str, token: str, command: list[str | int]) -> object:
        """Call Upstash and return its decoded result or raise RateLimitUnavailable on failure."""
        request = Request(
            url,
            data=json.dumps(command).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=3) as response:
                return json.load(response)["result"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise RateLimitUnavailable() from exc


def get_rate_limiter() -> UpstashRateLimiter:
    """Provide a rate limiter for a request."""
    return UpstashRateLimiter()
