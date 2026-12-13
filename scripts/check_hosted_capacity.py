"""Check five hosted slots once. Run the keyless loopback launcher first."""

import base64
import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from threading import Barrier, Event
from time import monotonic, sleep
from uuid import UUID, uuid4

from dotenv import dotenv_values

HOST = "crowdmind-cxen.onrender.com"
ENV_PATH = Path(__file__).resolve().parents[1] / "src/api/.env"
TIME_LIMIT = 600
REQUEST_TIMEOUT = 15
FIRST_REPORT_TARGET = 90
KNOWN_ERRORS = {
    "CAPACITY_REACHED", "INTERNAL_ERROR", "INSUFFICIENT_EVIDENCE", "LIVE_DISABLED",
    "MODEL_BUSY", "MODEL_OUTPUT_INVALID", "PROVIDER_QUOTA", "PROVIDER_UNAVAILABLE",
    "RATE_LIMIT_UNAVAILABLE", "RUN_INTERRUPTED", "RUN_TIMEOUT", "STORAGE_UNAVAILABLE",
    "USER_RATE_LIMIT",
}


class CheckFailed(Exception):
    """A safe, predefined check error."""


class AuthExpired(CheckFailed):
    pass


def read_token(values: dict[str, str | None], key: str) -> tuple[str, UUID]:
    token = values.get(key) or ""
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token):
        raise CheckFailed(f"Set a Supabase access token in {key} in src/api/.env.")
    payload = token.split(".")[1]
    try:
        subject = UUID(json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["sub"])
    except (KeyError, TypeError, ValueError):
        raise CheckFailed(f"{key} does not contain a readable Supabase account ID.") from None
    return token, subject


def request(
    path: str, deadline: float, stop: Event, *,
    token: str | None = None, data: dict | None = None, local: bool = False,
) -> tuple[int, dict]:
    if stop.is_set():
        raise AuthExpired("HTTP 401. Refresh the Supabase token before running again.")
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise CheckFailed("Exceeded the 10-minute measurement window.")
    headers = {"Accept": "application/json"}
    if token and not local:
        headers["Authorization"] = f"Bearer {token}"
    if data is not None:
        headers["Content-Type"] = "application/json"
    connection = (HTTPConnection("127.0.0.1", 8000, timeout=min(remaining, REQUEST_TIMEOUT)) if local
                  else HTTPSConnection(HOST, timeout=min(remaining, REQUEST_TIMEOUT)))
    try:
        connection.request("POST" if data is not None else "GET", path,
                           body=json.dumps(data) if data is not None else None, headers=headers)
        response = connection.getresponse()
        if response.status == 401:
            stop.set()
            raise AuthExpired("HTTP 401. Refresh the Supabase token before running again.")
        payload = response.read(2_000_001)
        if monotonic() >= deadline:
            raise CheckFailed("Exceeded the 10-minute measurement window.")
        parsed = json.loads(payload) if len(payload) <= 2_000_000 else None
        if not isinstance(parsed, dict):
            raise CheckFailed(f"Unexpected response for {path.split('/')[1]} (HTTP {response.status}).")
        return response.status, parsed
    except TimeoutError:
        raise CheckFailed(f"Request timed out for {path.split('/')[1]}. No retry attempted.") from None
    except (OSError, HTTPException, ValueError):
        raise CheckFailed(f"Request failed for {path.split('/')[1]}. No retry attempted.") from None
    finally:
        connection.close()


def error_code(value: object) -> str:
    return value if isinstance(value, str) and value in KNOWN_ERRORS else "UNKNOWN"


def report_id(status: int, response: dict) -> UUID:
    if status != 202:
        error = response.get("error")
        code = error_code(error.get("code")) if isinstance(error, dict) else "UNKNOWN"
        raise CheckFailed(f"Expected a new admission, received HTTP {status} ({code}).")
    try:
        return UUID(response["runId"])
    except (KeyError, ValueError, AttributeError, TypeError):
        raise CheckFailed("Admission did not include a valid run ID.") from None


def idea(number: int) -> dict:
    return {
        "name": f"Office lunch subscription {number} ({uuid4().hex[:8]})",
        "description": "A weekday lunch delivery plan with a rotating vegetarian menu and pause options.",
        "target_customer": "Office commuters in Bengaluru",
        "price_inr": "199",
        "category": "tiffin and home food delivery",
    }


def terminal_report(
    run: UUID, started: float, stop: Event, *, token: str | None = None, local: bool = False,
    on_queue: Callable[[tuple[int, int, int]], None] | None = None,
) -> tuple[float, str, str] | None:
    status, response = request(f"/runs/{run}", started + TIME_LIMIT, stop, token=token, local=local)
    if status != 200:
        raise CheckFailed(f"Could not read run status (HTTP {status}).")
    elapsed = monotonic() - started
    queue = response.get("queue")
    if isinstance(queue, dict) and on_queue is not None:
        position, total, estimate = (queue.get(key) for key in ("position", "total", "estimated_wait_seconds"))
        if type(position) is int and type(total) is int and type(estimate) is int:
            on_queue((position, total, estimate))
    usage = response.get("ai_usage")
    totals = []
    if isinstance(usage, dict):
        for field in ("input_tokens", "output_tokens", "calls_with_usage", "model_calls"):
            count = usage.get(field)
            if type(count) is int and count >= 0:
                totals.append(f"{field}={count}")
        steps = usage.get("steps")
        if isinstance(steps, list):
            for provider in ("groq", "workers_ai"):
                calls = sum(step["model_calls"] for step in steps
                            if isinstance(step, dict) and step.get("provider") == provider
                            and type(step.get("model_calls")) is int and step["model_calls"] >= 0)
                if calls:
                    totals.append(f"{provider}_calls={calls}")
    if response.get("status") == "succeeded" and isinstance(response.get("result"), dict):
        return elapsed, "completed", ", ".join(totals)
    if response.get("status") == "failed":
        return elapsed, error_code(response.get("failure_code")), ", ".join(totals)
    if response.get("status") not in {"queued", "running"}:
        raise CheckFailed("Unexpected run status.")
    return None


def active_runs(deadline: float, stop: Event, *, local: bool = False) -> int:
    status, payload = request("/status", deadline, stop, local=local)
    expected_live_mode = not local
    if status != 200 or payload.get("live_mode") is not expected_live_mode:
        raise CheckFailed("Expected live mode on Render and mock mode on loopback.")
    count = payload.get("active_runs")
    if type(count) is not int or payload.get("max_active_runs") != 5:
        raise CheckFailed("The status endpoint did not report the five-slot capacity.")
    return count


def run() -> int:
    # Use an allowlist and disable interpolation. No credentials are inherited by a child process.
    values = dotenv_values(ENV_PATH, interpolate=False)
    primary, owner = read_token(values, "TEMP_AUTH_TOKEN")
    secondary, other_owner = read_token(values, "TEMP_AUTH_TOKEN_SECOND")
    if owner == other_owner:
        raise CheckFailed("The capacity check requires two distinct authorized accounts.")
    stop = Event()

    started = monotonic()
    status, health = request("/health", started + TIME_LIMIT, stop)
    if status != 200 or health.get("status") != "ok":
        raise CheckFailed(f"Hosted health check failed (HTTP {status}).")
    print(f"Hosted health: {monotonic() - started:.3f}s", flush=True)

    started = monotonic()
    active_runs(started + TIME_LIMIT, stop, local=True)
    demo = report_id(*request("/simulate", started + TIME_LIMIT, stop, data=idea(0), local=True))
    while (result := terminal_report(demo, started, stop, local=True)) is None:
        sleep(0.2)
    print(f"Loopback keyless demo: {result[0]:.3f}s ({result[1]})", flush=True)
    if result[1] != "completed":
        return 1

    cutoff = monotonic() + TIME_LIMIT
    balances = []
    for token, label in ((primary, "primary"), (secondary, "secondary")):
        status, quota = request("/runs/quota", cutoff, stop, token=token)
        if status != 200 or type(quota.get("remaining")) is not int:
            raise CheckFailed(f"Could not verify the {label} hourly allowance.")
        balances.append(quota["remaining"])
    if sum(balances) < 5 or not all(2 <= balance <= 3 for balance in balances):
        raise CheckFailed("Need five hourly admissions across the two accounts.")
    if active_runs(cutoff, stop) != 0:
        raise CheckFailed("Hosted capacity is already in use. No live test runs submitted.")
    status, limits = request("/status", cutoff, stop)
    headroom = limits.get("live_admissions_remaining")
    if status != 200 or type(headroom) is not int or headroom < 5:
        raise CheckFailed("Could not confirm five rolling live admissions. No live test runs submitted.")
    tokens = (primary,) * balances[0] + (secondary,) * (5 - balances[0])

    start_gate = Barrier(5)

    def admit(payload: dict, token: str) -> tuple[float, UUID]:
        start_gate.wait()
        started = monotonic()
        return started, report_id(*request("/simulate", started + TIME_LIMIT, stop, token=token, data=payload))

    pending: dict[int, tuple[float, UUID, str]] = {}
    passed = True
    with ThreadPoolExecutor(max_workers=5) as executor:
        tasks = [executor.submit(admit, idea(number), token) for number, token in enumerate(tokens, 1)]
        for number, (task, token) in enumerate(zip(tasks, tokens, strict=True), 1):
            try:
                started, run_id = task.result()
            except AuthExpired:
                raise
            except CheckFailed as exc:
                print(f"Live run {number} was not confirmed admitted. {exc}", flush=True)
                passed = False
            else:
                pending[number] = started, run_id, token

    full = False
    if len(pending) == 5:
        cutoff = min(started for started, _, _ in pending.values()) + TIME_LIMIT
        full = active_runs(cutoff, stop) == 5
        if full:
            status, payload = request("/simulate", cutoff, stop, token=secondary, data=idea(6))
            error = payload.get("error")
            blocked = status == 503 and isinstance(error, dict) and error.get("code") == "CAPACITY_REACHED"
            print(f"Sixth request: HTTP {status}, capacity response {'confirmed' if blocked else 'not confirmed'}",
                  flush=True)
            passed &= blocked
            if status == 202:
                print("The sixth request was unexpectedly admitted and can consume a daily run.", flush=True)
        else:
            print("Five occupied slots were not observed together. Sixth request skipped.", flush=True)
            passed = False
    else:
        print("Fewer than five admissions. Sixth request skipped.", flush=True)

    released = False
    first_report = float("inf")
    seen_queue: dict[int, tuple[int, int, int]] = {}

    def poll(number: int, started: float, run_id: UUID, token: str) -> tuple[float, str, str]:
        def report_queue(snapshot: tuple[int, int, int]) -> None:
            if seen_queue.get(number) == snapshot:
                return
            seen_queue[number] = snapshot
            position, total, estimate = snapshot
            print(f"Live run {number} at {monotonic()-started:.1f}s: queued {position} of {total}, "
                  f"estimated wait {estimate}s", flush=True)

        while (result := terminal_report(run_id, started, stop, token=token, on_queue=report_queue)) is None:
            sleep(0.5)
        return result

    with ThreadPoolExecutor(max_workers=5) as executor:
        polls = {executor.submit(poll, number, *run): (number, run[0]) for number, run in pending.items()}
        for task in as_completed(polls):
            number, started = polls[task]
            try:
                result = task.result()
            except AuthExpired:
                raise
            except CheckFailed as exc:
                print(f"Live run {number}: {monotonic() - started:.3f}s ({exc})", flush=True)
                passed = False
                continue
            usage = f" [{result[2]}]" if result[2] else ""
            print(f"Live run {number}: {result[0]:.3f}s ({result[1]}){usage}", flush=True)
            passed &= result[1] == "completed"
            if result[1] == "completed":
                first_report = min(first_report, result[0])
            if full and not released and active_runs(started + TIME_LIMIT, stop) < 5:
                print("Slot release confirmed via hosted /status.", flush=True)
                released = True
    if not released:
        print("Slot release was not confirmed.", flush=True)
    if first_report >= FIRST_REPORT_TARGET:
        print("First report did not complete within 90 seconds.", flush=True)
        passed = False
    return 0 if passed and released and seen_queue else 1


def main() -> None:
    try:
        result = run()
    except CheckFailed as exc:
        print(str(exc), flush=True)
        result = 1
    raise SystemExit(result)


if __name__ == "__main__":
    main()
