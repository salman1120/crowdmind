"""Atomic per-model reservations and usage reconciliation in Upstash."""

import logging
import re
from dataclasses import dataclass
from math import ceil
from uuid import uuid4

from src.api.core.rate_limit import RateLimitUnavailable, UpstashRateLimiter
from src.api.observability.telemetry import event

MINUTE_LIMIT = 7_200
PUBLISHED_DAY_LIMIT = 200_000
DAY_LIMIT = PUBLISHED_DAY_LIMIT * 9 // 10
PUBLISHED_MINUTE_LIMIT = 8_000
# All keys for one model share a Redis Cluster hash tag.
LEDGER = """
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
local minute = now - tonumber(ARGV[11])
local day = now - 86400000
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', day)
local action, debit, hold = ARGV[1], ARGV[2], ARGV[3]
local amount, count = tonumber(ARGV[4]), tonumber(ARGV[5])
local remaining, reset = tonumber(ARGV[6]), tonumber(ARGV[7])
local minute_limit, day_limit, provider_limit = tonumber(ARGV[8]), tonumber(ARGV[9]), tonumber(ARGV[10])
local minute_tokens, day_tokens, minute_requests, day_requests, completed = 0, 0, 0, 0, 0
if action == 'release' then
    redis.call('ZREM', KEYS[1], debit, hold)
    return 0
end
if action == 'settle' and remaining < 0 and amount < 0 then return 0 end
local score
if action == 'settle' then
    score = redis.call('ZSCORE', KEYS[1], debit)
    if score and amount >= 0 then
        redis.call('ZREM', KEYS[1], debit)
        redis.call('ZADD', KEYS[1], score, hold .. ':s:' .. amount)
    end
    if remaining < 0 then return 0 end
end
local entries = redis.call('ZRANGE', KEYS[1], 0, -1, 'WITHSCORES')
for i = 1, #entries, 2 do
    local member, at = entries[i], tonumber(entries[i + 1])
    if action ~= 'claim' or member ~= debit then
        local cost = tonumber(string.match(member, ':(%d+)$'))
        day_tokens = day_tokens + cost
        day_requests = day_requests + 1
        if at > minute then
            minute_tokens = minute_tokens + cost
            minute_requests = minute_requests + 1
            if string.find(member, ':s:', 1, true) then completed = completed + cost end
        end
    end
end
local other = tonumber(redis.call('GET', KEYS[2]) or '0')
if action == 'settle' then
    -- The minute header includes our settled calls. Add only observed usage beyond them.
    local provider_guard = math.min(minute_limit, math.floor(provider_limit * 0.9))
    other = math.max(other, minute_limit - provider_guard + math.max(0, provider_limit - remaining - completed))
    local ttl = math.max(reset, redis.call('PTTL', KEYS[2]))
    redis.call('SET', KEYS[2], other, 'PX', ttl)
    return 0
end
local request_tokens = amount * (action == 'check' and 1 or count)
if minute_tokens + other + request_tokens > minute_limit or day_tokens + request_tokens > day_limit
    or minute_requests + count > 27 or day_requests + count > 900 then
    return 60
end
if action == 'check' then return 0 end
if action == 'claim' then redis.call('ZREM', KEYS[1], debit) end
redis.call('ZADD', KEYS[1], now, debit)
if count == 2 then redis.call('ZADD', KEYS[1], now, hold) end
redis.call('PEXPIRE', KEYS[1], 86400000)
return 0
"""

DAILY_USAGE = """
local clock = redis.call('TIME')
local cutoff = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000) - 86400000
local entries = redis.call('ZRANGEBYSCORE', KEYS[1], '(' .. cutoff, '+inf')
local total = 0
for _, member in ipairs(entries) do
    total = total + (tonumber(string.match(member, ':s:(%d+)$')) or 0)
end
return total
"""


DURATION_PART = re.compile(r"([0-9]+(?:\.[0-9]+)?)(ms|s|m|h)")
UNITS_MS = {"ms": 1, "s": 1000, "m": 60_000, "h": 3_600_000}


def reset_ms(value: str | None) -> int:
    """Return the next applicable budget reset time in milliseconds."""
    if not value or len(value) > 32:
        return 60_000
    parts = DURATION_PART.findall(value)
    if "".join(number + unit for number, unit in parts) != value:
        return 60_000
    return min(60_000, max(1, ceil(sum(float(n) * UNITS_MS[u] for n, u in parts))))


def remaining_tokens(value: str | None) -> int:
    """Return available tokens after applying the configured budget and usage."""
    if value is None or not value.isascii() or not value.isdecimal() or len(value) > 10:
        return -1
    return int(value)


class ModelCapacityError(Exception):
    """Raised when model dispatch exceeds the available provider budget."""
    def __init__(self, retry_after: int = 60) -> None:
        self.retry_after = retry_after


class ModelRequestTooLarge(Exception):
    """The serialized request leaves no room for completion in this step."""


@dataclass(frozen=True)
class Reservation:
    """Track budget reserved for an inference call and its validation retry."""
    model: str
    debit: str
    validation: str | None = None


class GroqBudget:
    """Reserve and settle per-model Groq token allocations in Redis."""
    minute_ms = 60_000

    def has_headroom(self, allocations: dict[str, int]) -> bool:
        """Return whether all requested model allocations fit the current budget."""
        return all(self.command(model, "check", amount=tokens, count=8) == 0 for model, tokens in allocations.items())

    def daily_usage(self, model: str) -> int:
        """Read today's recorded token use for the given model."""
        url, token = UpstashRateLimiter.settings()
        return UpstashRateLimiter.eval_command(url, token, [
            "EVAL", DAILY_USAGE, 1, f"crowdmind:groq:{{{model}}}:ledger",
        ], 2_147_483_647)

    def command(self, model: str, action: str, debit: str = "", hold: str = "", amount: int = 0,
                count: int = 1, remaining: int = -1, reset: int = 60_000, provider_limit: int = 8_000) -> int:
        """Execute a model budget operation against Redis."""
        url, token = UpstashRateLimiter.settings()
        key = f"crowdmind:groq:{{{model}}}"
        return UpstashRateLimiter.eval_command(url, token, [
            "EVAL", LEDGER, 2, f"{key}:ledger", f"{key}:observation",
            action, debit, hold, amount, count, remaining, reset, MINUTE_LIMIT, DAY_LIMIT, provider_limit, self.minute_ms,
        ], 60)

    def reserve(self, model: str, tokens: int, *, validation: bool = False) -> Reservation:
        """Reserve the estimated tokens for a dispatch or raise a capacity error."""
        identifier = uuid4().hex
        debit = f"{identifier}:r:{tokens}"
        hold = f"{identifier}-validation:r:{tokens}" if validation else None
        wait = self.command(model, "reserve", debit, hold or "", tokens, 2 if validation else 1)
        if wait:
            raise ModelCapacityError(wait)
        return Reservation(model, debit, hold)

    def claim_validation(self, reservation: Reservation, tokens: int) -> Reservation:
        """Claim the reserved validation retry for the current run step."""
        assert reservation.validation is not None
        wait = self.command(reservation.model, "claim", reservation.validation, amount=tokens)
        if wait:
            raise ModelCapacityError(wait)
        return Reservation(reservation.model, reservation.validation)

    def settle(self, reservation: Reservation, actual: int | None, remaining: str | None,
               reset: str | None, limit: str | None) -> None:
        """Reconcile a model reservation with the provider's reported usage."""
        identifier = reservation.debit.split(":", 1)[0]
        limit_tokens = remaining_tokens(limit)
        self.command(reservation.model, "settle", reservation.debit, identifier,
                     -1 if actual is None else actual, remaining=remaining_tokens(remaining),
                     reset=reset_ms(reset), provider_limit=limit_tokens if limit_tokens > 0 else PUBLISHED_MINUTE_LIMIT)

    def release_undispatched(self, reservation: Reservation) -> None:
        """Return an allocation that was reserved but never dispatched."""
        self.release(reservation.model, reservation.debit, reservation.validation or "")

    def release_validation(self, reservation: Reservation) -> None:
        """Return any unused validation-retry reservation."""
        if reservation.validation is not None:
            self.release(reservation.model, hold=reservation.validation)

    def release(self, model: str, debit: str = "", hold: str = "") -> None:
        """Release the unused remainder of a Groq reservation."""
        try:
            self.command(model, "release", debit, hold=hold)
        except RateLimitUnavailable:
            # An uncertain release stays charged until the rolling window ages it out.
            event(logging.WARNING, "model.budget", "reservation_release_unconfirmed", provider="groq",
                  model=model, code="MODEL_BUDGET_UNAVAILABLE")
