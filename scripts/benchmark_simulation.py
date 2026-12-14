"""Measure keyless graph wall time and verify output across concurrent runs."""

import json
import logging
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from statistics import median, quantiles
from threading import Barrier
from time import perf_counter

from src.api.schemas.product import IdeaInput
from src.api.simulation.simulation_graph import mock_chat, run_simulation

IDEA = IdeaInput(
    name="Lunchbox Club", description="Weekday lunch subscription",
    target_customer="Office workers", price_inr="1799.00",
)


def sample(barrier: Barrier | None = None) -> tuple[dict[str, float], str]:
    stages: dict[str, float] = defaultdict(float)
    previous = None
    if barrier:
        barrier.wait(timeout=5)
    start = perf_counter()
    last = start

    def node(step: str, _progress: int) -> None:
        nonlocal last, previous
        now = perf_counter()
        if previous is not None:
            stages[previous] += (now - last) * 1000
        previous, last = step, now

    result = run_simulation(IDEA, mock_chat(IDEA), node)
    finish = perf_counter()
    assert previous is not None
    stages[previous] += (finish - last) * 1000
    stages["total"] = (finish - start) * 1000
    return dict(stages), result.model_dump_json()


def main() -> None:
    logging.disable(logging.CRITICAL)
    for _ in range(8):
        sample()
    serial = [sample() for _ in range(40)]
    parallel = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        for _ in range(8):
            barrier = Barrier(5)
            jobs = [pool.submit(sample, barrier) for _ in range(5)]
            parallel.extend(job.result() for job in jobs)
    assert len({result for _, result in serial + parallel}) == 1
    for label, samples in (("serial", serial), ("five concurrent", parallel)):
        series = {key: [values[key] for values, _ in samples] for key in samples[0][0]}
        print(label, json.dumps({
            key: {"p50": round(median(values), 3), "p95": round(quantiles(values, n=100)[94], 3)}
            for key, values in series.items()
        }))


if __name__ == "__main__":
    main()
