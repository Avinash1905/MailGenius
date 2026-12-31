"""Thread-safe LRU/TTL cache and deterministic content hashing helpers."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

K = TypeVar("K")
V = TypeVar("V")


def sha256_bytes(data: bytes) -> str:
    """Return the lowercase hexadecimal SHA-256 digest of ``data``."""
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str, *, normalize_whitespace: bool = False) -> str:
    """Return the SHA-256 digest of a UTF-8 string."""
    payload = " ".join(text.split()) if normalize_whitespace else text
    return sha256_bytes(payload.encode("utf-8"))


def content_fingerprint(
    parts: Mapping[str, Any],
    *,
    length: int = 32,
) -> str:
    """Compute a stable SHA-256 fingerprint from a JSON-serializable mapping."""
    canonical = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
    digest = sha256_text(canonical)
    return digest[:length] if 0 < length < len(digest) else digest


@dataclass(slots=True)
class CacheStats:
    """Operational counters exposed by ``LRUTTLCache``."""

    hits: int = 0
    misses: int = 0
    evictions: int = 0
    expirations: int = 0
    size: int = 0

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0


@dataclass(slots=True)
class _CacheEntry(Generic[V]):
    value: V
    expires_at: float | None


class LRUTTLCache(Generic[K, V]):
    """Bounded least-recently-used cache with optional per-item TTL."""

    def __init__(
        self,
        maxsize: int = 1024,
        *,
        default_ttl_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if maxsize <= 0:
            raise ValueError("maxsize must be positive")
        if default_ttl_seconds is not None and default_ttl_seconds <= 0:
            raise ValueError("default_ttl_seconds must be positive when set")

        self.maxsize = maxsize
        self.default_ttl_seconds = default_ttl_seconds
        self._clock = clock
        self._lock = threading.RLock()
        self._store: OrderedDict[K, _CacheEntry[V]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._expirations = 0

    def _is_expired(self, entry: _CacheEntry[V], now: float) -> bool:
        return entry.expires_at is not None and now >= entry.expires_at

    def get(self, key: K, default: V | None = None) -> V | None:
        now = self._clock()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                return default
            if self._is_expired(entry, now):
                del self._store[key]
                self._expirations += 1
                self._misses += 1
                return default
            self._store.move_to_end(key)
            self._hits += 1
            return entry.value

    def set(self, key: K, value: V, *, ttl_seconds: float | None = None) -> None:
        now = self._clock()
        effective_ttl = self.default_ttl_seconds if ttl_seconds is None else ttl_seconds
        if effective_ttl is not None and effective_ttl <= 0:
            self.delete(key)
            return
        expires_at = (now + effective_ttl) if effective_ttl is not None else None
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = _CacheEntry(value=value, expires_at=expires_at)
            while len(self._store) > self.maxsize:
                self._store.popitem(last=False)
                self._evictions += 1

    def get_or_set(
        self,
        key: K,
        factory: Callable[[], V],
        *,
        ttl_seconds: float | None = None,
    ) -> V:
        sentinel: Any = object()
        cached = self.get(key, default=sentinel)
        if cached is not sentinel:
            return cached  # type: ignore[return-value]
        value = factory()
        self.set(key, value, ttl_seconds=ttl_seconds)
        return value

    def delete(self, key: K) -> bool:
        with self._lock:
            return self._store.pop(key, None) is not None

    def purge_expired(self) -> int:
        now = self._clock()
        removed = 0
        with self._lock:
            expired_keys = [k for k, v in self._store.items() if self._is_expired(v, now)]
            for key in expired_keys:
                del self._store[key]
                removed += 1
            self._expirations += removed
        return removed

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def stats(self) -> CacheStats:
        with self._lock:
            return CacheStats(
                hits=self._hits,
                misses=self._misses,
                evictions=self._evictions,
                expirations=self._expirations,
                size=len(self._store),
            )

    def __contains__(self, key: object) -> bool:
        now = self._clock()
        with self._lock:
            entry = self._store.get(key)  # type: ignore[arg-type]
            if entry is None:
                return False
            if self._is_expired(entry, now):
                del self._store[key]  # type: ignore[arg-type]
                self._expirations += 1
                return False
            return True

    def __len__(self) -> int:
        with self._lock:
            return len(self._store)
