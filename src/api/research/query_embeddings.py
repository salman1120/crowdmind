"""Bounded, short-lived reuse of identical search vectors within an API process."""

import hashlib
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future
from threading import Lock
from time import monotonic

Key = tuple[str, str, bytes]
Vector = tuple[float, ...]


class QueryEmbeddingCache:
    """Cache and coalesce repeated query embeddings."""
    def __init__(self, capacity: int = 256, ttl_seconds: int = 3600) -> None:
        self.capacity = capacity
        self.ttl_seconds = ttl_seconds
        self._values: OrderedDict[Key, tuple[float, Vector]] = OrderedDict()
        self._pending: dict[Key, Future[Vector]] = {}
        self._lock = Lock()

    def get(
        self, namespace: str, category: str, queries: list[str],
        embed: Callable[[list[str]], list[list[float]]],
    ) -> tuple[list[Vector], int]:
        """Return cached query vectors and embed any missing inputs."""
        sources: list[Future[Vector] | Vector] = []
        misses: dict[Key, str] = {}
        with self._lock:
            now = monotonic()
            for query in queries:
                key = namespace, category, hashlib.sha256(query.encode()).digest()
                cached = self._values.get(key)
                if cached is not None and cached[0] > now:
                    self._values.move_to_end(key)
                    sources.append(cached[1])
                    continue
                self._values.pop(key, None)
                if key not in self._pending:
                    self._pending[key] = Future()
                    misses[key] = query
                sources.append(self._pending[key])

        if misses:
            try:
                vectors = [tuple(vector) for vector in embed(list(misses.values()))]
                if len(vectors) != len(misses):
                    raise ValueError("Embedding count did not match query count")
            except BaseException as exc:
                with self._lock:
                    for key in misses:
                        self._pending.pop(key).set_exception(exc)
                raise
            with self._lock:
                expires_at = monotonic() + self.ttl_seconds
                for key, vector in zip(misses, vectors, strict=True):
                    self._values[key] = expires_at, vector
                    if len(self._values) > self.capacity:
                        self._values.popitem(last=False)
                    self._pending.pop(key).set_result(vector)

        return [source.result() if isinstance(source, Future) else source for source in sources], len(misses)
