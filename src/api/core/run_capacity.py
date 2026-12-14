"""Atomic expiring worker capacity shared by API instances."""

import asyncio
import logging
from contextlib import suppress
from time import monotonic
from uuid import uuid4

from starlette.concurrency import run_in_threadpool

from src.api.core.rate_limit import RateLimitUnavailable, UpstashRateLimiter
from src.api.observability.telemetry import event

LEASE_SECONDS = 120
RENEW_SECONDS = 30
RETRY_SECONDS = 3
REDIS_KEY = "crowdmind:run-capacity:v1"

# Repair this instance's leases after an outage before admitting a new worker.
# Redis supplies the clock so hosts with skewed clocks agree about expiration.
SYNC_CAPACITY = """
local key = KEYS[1]
local claim = ARGV[1]
local limit = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])
local retired = tonumber(ARGV[4])
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', key, '-inf', now)
for i = 5, 4 + retired do
    redis.call('ZREM', key, ARGV[i])
end
for i = 5 + retired, #ARGV do
    redis.call('ZADD', key, now + ttl, ARGV[i])
end
local count = redis.call('ZCARD', key)
if claim ~= '' and count < limit then
    redis.call('ZADD', key, now + ttl, claim)
    redis.call('PEXPIRE', key, ttl)
    return 1
end
if count > 0 then redis.call('PEXPIRE', key, ttl) end
if claim ~= '' then return 0 end
return count
"""


class RedisRunCapacity:
    """Maintain the shared active-run lease set with Redis."""
    def __init__(self, url: str, token: str, *, lease_ms: int = LEASE_SECONDS * 1000) -> None:
        self.url = url
        self.token = token
        self.lease_ms = lease_ms

    def sync(self, limit: int, claim: str, active: tuple[str, ...], retired: tuple[str, ...]) -> int:
        """Apply a lease action and return the resulting shared count."""
        command: list[str | int] = [
            "EVAL", SYNC_CAPACITY, 1, REDIS_KEY, claim, limit, self.lease_ms, len(retired), *retired, *active,
        ]
        return UpstashRateLimiter.eval_command(self.url, self.token, command, 1 if claim else 2**53 - 1)


class RunCapacity:
    """Track owned capacity leases and coordinate them with the shared pool."""
    def __init__(self, limit: int, redis: RedisRunCapacity | None = None) -> None:
        self.limit = limit
        self.redis = redis
        self._lock = asyncio.Lock()
        self._active: set[str] = set()
        self._possibly_shared: set[str] = set()
        self._retired: dict[str, float] = {}
        self._retry_at = 0.0

    @classmethod
    def from_env(cls, limit: int) -> "RunCapacity":
        """Build a capacity pool from runtime settings and the configured slot limit."""
        try:
            backend = RedisRunCapacity(*UpstashRateLimiter.settings())
        except RateLimitUnavailable:
            backend = None
        return cls(limit, backend)

    async def _sync(self, claim: str = "") -> int | None:
        now = monotonic()
        if self.redis is None or now < self._retry_at:
            return None
        self._retired = {token: until for token, until in self._retired.items() if until > now}
        self._possibly_shared.update(self._active)
        if claim:
            self._possibly_shared.add(claim)
        exchange = asyncio.create_task(run_in_threadpool(
            self.redis.sync, self.limit, claim, tuple(self._active), tuple(self._retired),
        ))
        try:
            result = await asyncio.shield(exchange)
        except asyncio.CancelledError:
            # Keep the local lock until this write settles so a release can't race a late renewal.
            with suppress(RateLimitUnavailable):
                await asyncio.shield(exchange)
            raise
        except RateLimitUnavailable as exc:
            if not self._retry_at:
                event(logging.WARNING, "simulation.capacity", "local_fallback", code="REDIS_UNAVAILABLE", error=exc)
            self._retry_at = monotonic() + RETRY_SECONDS
            return None
        if self._retry_at:
            event(logging.INFO, "simulation.capacity", "shared_restored")
            self._retry_at = 0.0
        self._retired.clear()
        return result

    async def try_acquire(self) -> str | None:
        """Return a new capacity lease if a slot is available, or None."""
        async with self._lock:
            if len(self._active) >= self.limit:
                return None
            token = uuid4().hex
            try:
                admitted = await self._sync(token)
            except asyncio.CancelledError:
                self._retire(token)
                raise
            if admitted == 0:
                self._possibly_shared.discard(token)
                return None
            self._active.add(token)
            return token

    async def acquire(self) -> str:
        """Wait for and return a capacity lease."""
        while True:
            token = await self.try_acquire()
            if token is not None:
                return token
            await asyncio.sleep(1)

    def _retire(self, token: str) -> None:
        if token in self._possibly_shared:
            self._possibly_shared.remove(token)
            self._retired[token] = monotonic() + LEASE_SECONDS

    async def release(self, token: str) -> None:
        """Release the supplied reservation or lease from its owning pool."""
        async with self._lock:
            if token in self._active:
                self._active.remove(token)
                self._retire(token)
                if self._retired:
                    await self._sync()

    async def count(self) -> int:
        """Return the current active slot count."""
        async with self._lock:
            shared = await self._sync()
            return len(self._active) if shared is None else shared

    async def renew(self) -> None:
        """Renew the active Redis leases still held by this process."""
        async with self._lock:
            if self._active or self._retired:
                await self._sync()

    async def maintain(self) -> None:
        """Keep renewing local leases until the maintenance task is cancelled."""
        while True:
            await asyncio.sleep(RENEW_SECONDS)
            await self.renew()

    async def close(self) -> None:
        """Release resources and outstanding leases owned by this instance."""
        async with self._lock:
            for token in self._active:
                self._retire(token)
            self._active.clear()
            if self._retired:
                await self._sync()
