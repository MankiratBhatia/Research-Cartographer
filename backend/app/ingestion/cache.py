"""On-disk cache of raw responses, with a TTL.

Keyed by a hash of the full request identity (query, sort, size, offset) so the same
query under a different sort order does not collide. A TTL of 0 disables caching; an
infinite TTL (`math.inf`) never expires (Wikipedia responses keyed by revision). Files end in
`suffix` (`.xml` by default, the arXiv API's entries; the learning sources use `.html` and
`.json`).
"""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Callable
from pathlib import Path

import structlog

log = structlog.get_logger(__name__)


class ResponseCache:
    def __init__(
        self,
        directory: Path,
        ttl_seconds: float,
        clock: Callable[[], float] = time.time,
        *,
        suffix: str = ".xml",
    ) -> None:
        self._dir = directory
        self._ttl = ttl_seconds
        self._clock = clock
        self._suffix = suffix

    @staticmethod
    def make_key(*parts: object) -> str:
        return hashlib.sha256("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()

    def _path(self, key: str) -> Path:
        return self._dir / f"{key}{self._suffix}"

    def get(self, key: str) -> str | None:
        if self._ttl <= 0:
            return None
        path = self._path(key)
        try:
            age = self._clock() - path.stat().st_mtime
            if age > self._ttl:
                return None
            return path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            log.warning("arxiv_cache_read_failed", path=str(path), error=str(exc))
            return None

    def put(self, key: str, body: str) -> None:
        if self._ttl <= 0:
            return
        path = self._path(key)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            # Write-then-rename so a crash never leaves a truncated cache entry.
            tmp.write_text(body, encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            log.warning("arxiv_cache_write_failed", path=str(path), error=str(exc))
