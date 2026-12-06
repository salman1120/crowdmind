"""Check five hosted slots once. Run the keyless loopback launcher first."""

import base64
import json
import re
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from threading import Barrier, Event
from time import monotonic, sleep
from uuid import UUID, uuid4

from dotenv import dotenv_values

HOST = "crowdmind-cxen.onrender.com"
ENV_PATH = Path(__file__).resolve().parents[1] / "src/api/.env"
TIME_LIMIT = 90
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
        raise CheckFailed("Exceeded the 90-second measurement window.")
    headers = {"Accept": "application/json"}
    if token and not local:
        headers["Authorization"] = f"Bearer {token}"
    if data is not None:
        headers["Content-Type"] = "application/json"
    connection = (HTTPConnection("127.0.0.1", 8000, timeout=remaining) if local
                  else HTTPSConnection(HOST, timeout=remaining))
    try:
        connection.request("POST" if data is not None else "GET", path,
                           body=json.dumps(data) if data is not None else None, headers=headers)
        response = connection.getresponse()
        if response.status == 401:
            stop.set()
            raise AuthExpired("HTTP 401. Refresh the Supabase token before running again.")
        payload = response.read(2_000_001)
        if monotonic() >= deadline:
            raise CheckFailed("Exceeded the 90-second measurement window.")
        parsed = json.loads(payload) if len(payload) <= 2_000_000 else None
        if not isinstance(parsed, dict):
            raise CheckFailed(f"Unexpected response for {path.split('/')[1]} (HTTP {response.status}).")
        return response.status, parsed
    except TimeoutError:
        raise CheckFailed("Exceeded the 90-second measurement window.") from None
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
) -> tuple[float, str, str] | None:
    status, response = request(f"/runs/{run}", started + TIME_LIMIT, stop, token=token, local=local)
    if status != 200:
        raise CheckFailed(f"Could not read run status (HTTP {status}).")
    elapsed = monotonic() - started
    usage = response.get("ai_usage")
    totals = []
    if isinstance(usage, dict):
        for field in ("input_tokens", "output_tokens", "calls_with_usage", "model_calls"):
            count = usage.get(field)
            if type(count) is int and count >= 0:
                totals.append(f"{field}={count}")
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
    for token, label in ((primary, "primary"), (secondary, "secondary")):
        status, quota = request("/runs/quota", cutoff, stop, token=token)
        if status != 200 or quota.get("remaining") != 3:
            raise CheckFailed(f"The {label} account needs three available hourly slots.")
    if active_runs(cutoff, stop) != 0:
        raise CheckFailed("Hosted capacity is already in use. No live test runs submitted.")

    start_gate = Barrier(5)

    def admit(payload: dict, token: str) -> tuple[float, UUID]:
        start_gate.wait()
        started = monotonic()
        return started, report_id(*request("/simulate", started + TIME_LIMIT, stop, token=token, data=payload))

    pending: dict[int, tuple[float, UUID, str]] = {}
    passed = True
    with ThreadPoolExecutor(max_workers=5) as executor:
        tokens = (primary, primary, primary, secondary, secondary)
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
    while pending:
        for number, (started, run_id, token) in list(pending.items()):
            try:
                result = terminal_report(run_id, started, stop, token=token)
            except AuthExpired:
                raise
            except CheckFailed as exc:
                print(f"Live run {number}: {monotonic() - started:.3f}s ({exc})", flush=True)
                passed = False
                del pending[number]
                continue
            if result is None:
                continue
            usage = f" [{result[2]}]" if result[2] else ""
            print(f"Live run {number}: {result[0]:.3f}s ({result[1]}){usage}", flush=True)
            passed &= result[1] == "completed"
            del pending[number]
            if full and not released and active_runs(started + TIME_LIMIT, stop) < 5:
                print("Slot release confirmed via hosted /status.", flush=True)
                released = True
        if pending:
            sleep(0.5)
    if not released:
        print("Slot release was not confirmed.", flush=True)
    return 0 if passed and released else 1


def main() -> None:
    try:
        result = run()
    except CheckFailed as exc:
        print(str(exc), flush=True)
        result = 1
    raise SystemExit(result)


if __name__ == "__main__":
    main()
