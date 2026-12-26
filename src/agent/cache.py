"""Thread-safe 15-minute sliding TTL query result cache."""

from __future__ import annotations

import hashlib
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, Optional

DEFAULT_TTL_SECONDS = 900  # 15 minutes
DEFAULT_MAX_ENTRIES = 256


class SlidingQueryCache:
    """LRU + sliding-window TTL cache for normalized SQL query results."""

    def __init__(
        self,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        max_entries: int = DEFAULT_MAX_ENTRIES,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._store: OrderedDict[str, tuple[float, Dict[str, Any]]] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def make_key(sql: str) -> str:
        normalized = " ".join(sql.strip().lower().split())
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def get(self, sql: str) -> Optional[Dict[str, Any]]:
        key = self.make_key(sql)
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if now >= expires_at:
                del self._store[key]
                return None
            # Slide expiration window and refresh LRU order.
            self._store[key] = (now + self.ttl_seconds, value)
            self._store.move_to_end(key)
            return value

    def set(self, sql: str, value: Dict[str, Any]) -> None:
        key = self.make_key(sql)
        expires_at = time.monotonic() + self.ttl_seconds
        with self._lock:
            self._store[key] = (expires_at, value)
            self._store.move_to_end(key)
            while len(self._store) > self.max_entries:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


query_cache = SlidingQueryCache()
