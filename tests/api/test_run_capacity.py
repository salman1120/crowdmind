import asyncio
import json
import os
import socket
from collections.abc import Callable
from io import BytesIO
from threading import Event
from urllib.request import Request
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.api import main
from src.api.simulation import execution
from src.api.core import rate_limit
from src.api.core import run_capacity
from src.api.core.rate_limit import RateLimitUnavailable
from src.api.core.run_capacity import RedisRunCapacity, RunCapacity
from tests.api.test_simulate import IDEA


class UnavailableRedis(RedisRunCapacity):
    requests = 0

    def sync(self, limit: int, claim: str, active: tuple[str, ...], retired: tuple[str, ...]) -> int:
        self.requests += 1
        raise RateLimitUnavailable()


def test_outage_falls_back_to_a_bounded_local_pool() -> None:
    async def exercise() -> None:
        redis = UnavailableRedis("", "")
        first, second = RunCapacity(5, redis), RunCapacity(5, redis)
        claims = await asyncio.gather(*(pool.try_acquire() for pool in (first, second) for _ in range(8)))
        assert sum(token is not None for token in claims) == 10
        assert await first.count() == await second.count() == 5
        assert redis.requests == 2
        assert claims[0] is not None
        await first.release(claims[0])
        assert await first.count() == 4
        assert await first.try_acquire() is not None
        await first.close()
        assert await first.count() == 0

    asyncio.run(exercise())


@pytest.fixture
def redis_wire(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[str | int]], int | str | None]:
    port = os.getenv("CROWDMIND_TEST_REDIS_PORT")
    if not port:
        pytest.skip("requires a disposable loopback Redis service")
    monkeypatch.setattr(run_capacity, "REDIS_KEY", f"crowdmind:test-capacity:{uuid4().hex}")

    def command(args: list[str | int]) -> int | str | None:
        fields = [str(item).encode() for item in args]
        request = f"*{len(fields)}\r\n".encode() + b"".join(
            f"${len(field)}\r\n".encode() + field + b"\r\n" for field in fields
        )
        with socket.create_connection(("127.0.0.1", int(port)), timeout=3) as connection:
            connection.sendall(request)
            with connection.makefile("rb") as response:
                reply = response.readline()
                if reply.startswith(b"$"):
                    length = int(reply[1:].strip())
                    return response.read(length).decode() if length >= 0 else None
        assert reply.startswith(b":"), reply.decode()
        return int(reply[1:].strip())

    def rest(request: Request, *, timeout: int) -> BytesIO:
        assert request.full_url == "https://redis.example.test"
        assert request.get_header("Authorization") == "Bearer synthetic-token"
        assert timeout == 3 and request.data
        return BytesIO(json.dumps({"result": command(json.loads(request.data))}).encode())

    monkeypatch.setattr(rate_limit, "urlopen", rest)
    return command


def test_two_instances_claim_atomically_and_prune_an_expired_member(redis_wire) -> None:
    async def exercise() -> None:
        remote = RedisRunCapacity("https://redis.example.test", "synthetic-token")
        a, b = RunCapacity(5, remote), RunCapacity(5, remote)
        pools = (a, b) * 8
        tokens = await asyncio.gather(*(pool.try_acquire() for pool in pools))
        live = [(pool, token) for pool, token in zip(pools, tokens, strict=True) if token is not None]
        assert len(live) == await a.count() == await b.count() == 5
        assert 0 < redis_wire(["PTTL", run_capacity.REDIS_KEY]) <= 120_000
        owner, token = live[0]
        other = b if owner is a else a
        # Simulate reaching expiry with no further heartbeat from this owner.
        assert redis_wire(["ZADD", run_capacity.REDIS_KEY, "XX", 0, token]) == 0
        assert await other.count() == 4
        assert await other.try_acquire() is not None
        assert await other.count() == 5

    asyncio.run(exercise())


def test_unrenewed_lease_expires_on_redis_clock(redis_wire) -> None:
    async def exercise() -> None:
        remote = RedisRunCapacity("https://redis.example.test", "synthetic-token", lease_ms=100)
        crashed, survivor = RunCapacity(1, remote), RunCapacity(1, remote)
        assert await crashed.try_acquire() is not None
        # The first process disappears without closing its pool or renewing.
        await asyncio.sleep(0.15)
        assert redis_wire(["EXISTS", run_capacity.REDIS_KEY]) == 0
        assert await survivor.try_acquire() is not None

    asyncio.run(exercise())


def test_redis_recovery_accounts_for_fallback_work_and_cleans_retired_lease(redis_wire, monkeypatch) -> None:
    class Switchable(RedisRunCapacity):
        down = False

        def sync(self, limit: int, claim: str, active: tuple[str, ...], retired: tuple[str, ...]) -> int:
            if self.down:
                raise RateLimitUnavailable()
            return super().sync(limit, claim, active, retired)

    async def exercise() -> None:
        now = 100.0
        monkeypatch.setattr(run_capacity, "monotonic", lambda: now)
        remote = Switchable("https://redis.example.test", "synthetic-token")
        a = RunCapacity(5, remote)
        b = RunCapacity(5, RedisRunCapacity("https://redis.example.test", "synthetic-token"))
        original = await a.try_acquire()
        assert original is not None
        remote.down = True
        await a.release(original)
        local = [await a.try_acquire() for _ in range(3)]
        assert all(local) and await a.count() == 3
        assert await b.count() == 1
        remote.down = False
        now += run_capacity.RETRY_SECONDS
        await a.renew()
        assert await b.count() == 3
        assert await b.try_acquire() is not None
        assert await b.try_acquire() is not None
        assert await b.try_acquire() is None
        assert await a.count() == 5
        # A heartbeat refreshes leases even while no new jobs are being admitted.
        before = redis_wire(["EVAL", "return tonumber(redis.call('ZSCORE', KEYS[1], ARGV[1]))", 1,
                             run_capacity.REDIS_KEY, local[0]])
        await asyncio.sleep(0.02)
        await a.renew()
        after = redis_wire(["EVAL", "return tonumber(redis.call('ZSCORE', KEYS[1], ARGV[1]))", 1,
                            run_capacity.REDIS_KEY, local[0]])
        assert after > before
        await a.close()
        assert await b.count() == 2

    asyncio.run(exercise())


def test_status_and_admission_use_the_other_instances_leases(redis_wire, monkeypatch, mock_identity) -> None:
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", "https://redis.example.test")
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", "synthetic-token")
    monkeypatch.setattr(execution.GroqBudget, "daily_usage", lambda *_: 0)
    other = RunCapacity.from_env(5)
    with TestClient(main.app) as client:
        assert client.get("/status").json()["active_runs"] == 0
        assert client.portal is not None
        tokens = [client.portal.call(other.try_acquire) for _ in range(5)]
        assert all(tokens)
        assert client.get("/status").json()["active_runs"] == 5
        response = client.post("/simulate", json=IDEA)
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "CAPACITY_REACHED"
        client.portal.call(other.close)
        assert client.get("/status").json()["active_runs"] == 0
        assert client.post("/simulate", json=IDEA).status_code == 202


def test_cancelling_a_redis_operation_does_not_let_release_overtake_it() -> None:
    async def exercise() -> None:
        started, proceed = Event(), Event()

        class BlockingRedis(RedisRunCapacity):
            def sync(self, limit: int, claim: str, active: tuple[str, ...], retired: tuple[str, ...]) -> int:
                if not claim and active:
                    started.set()
                    assert proceed.wait(3)
                return 1 if claim else 0

        capacity = RunCapacity(5, BlockingRedis("", ""))
        token = await capacity.try_acquire()
        assert token is not None
        renew = asyncio.create_task(capacity.renew())
        assert await asyncio.to_thread(started.wait, 2)
        renew.cancel()
        release = asyncio.create_task(capacity.release(token))
        try:
            await asyncio.sleep(0)
            assert not release.done()
        finally:
            proceed.set()
        with pytest.raises(asyncio.CancelledError):
            await renew
        await release
        assert await capacity.count() == 0

    asyncio.run(exercise())
