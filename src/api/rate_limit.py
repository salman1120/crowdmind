import hashlib
import hmac
import json
import os
from urllib.request import Request, urlopen
from uuid import UUID
from .telemetry import timed_step

# The caller holds a per-user Postgres transaction lock. Rebuild from committed
# admissions so Redis eviction or a failed DB commit cannot alter the allowance.
CHECK_WINDOW = """
redis.call('DEL', KEYS[1])
local now = tonumber(ARGV[1])
for i = 2, #ARGV, 2 do
    redis.call('ZADD', KEYS[1], ARGV[i+1], ARGV[i])
end
redis.call('PEXPIRE', KEYS[1], 3600000)
local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
if redis.call('ZCARD', KEYS[1]) < 3 then return 0 end
return math.max(1, math.ceil((tonumber(oldest[2]) + 3600000 - now) / 1000))
"""


class RateLimitUnavailable(Exception):
    pass


class UserRateLimited(Exception):
    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after


class UpstashRateLimiter:
    @timed_step("provider.upstash.admission")
    def check(self, user_id: UUID, now_ms: int, admissions: list[tuple[UUID, int]]) -> None:
        url = os.environ.get("UPSTASH_REDIS_REST_URL", "").rstrip("/")
        token = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")
        if not url.startswith("https://") or not token:
            raise RateLimitUnavailable()
        user_key = hmac.new(token.encode(), user_id.bytes, hashlib.sha256).hexdigest()
        command = ["EVAL", CHECK_WINDOW, 1, f"crowdmind:admissions:{user_key}", now_ms]
        for run_id, admitted_ms in admissions:
            command.extend((str(run_id), admitted_ms))
        request = Request(
            url,
            data=json.dumps(command).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=3) as response:
                retry_after = json.load(response)["result"]
        except (OSError, ValueError, KeyError, TypeError):
            raise RateLimitUnavailable() from None
        if type(retry_after) is not int or not 0 <= retry_after <= 3600:
            raise RateLimitUnavailable()
        if retry_after:
            raise UserRateLimited(retry_after)


def get_rate_limiter() -> UpstashRateLimiter:
    return UpstashRateLimiter()
