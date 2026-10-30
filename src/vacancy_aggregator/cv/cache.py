"""Built PDFs by their source (spec 011 §2; plan §1).

A PDF is determined by the engine and the source text, and the source by the profile, the
variant, the template and the registry — so the key is a hash of the source: an unchanged
resume is not rebuilt and nothing has to be invalidated. Files live in `VA_DATA_DIR/cv-cache/`;
over the limit the least recently used ones go.
"""

import asyncio
import contextlib
import hashlib
import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from vacancy_aggregator.config.env import get_env

# Raise when the build itself changes (LuaLaTeX flags, Playwright settings): old PDFs are dropped.
BUILD_VERSION = "1"
LIMIT = 100


class PdfCache:
    def __init__(self, directory: Path, limit: int = LIMIT) -> None:
        self.directory = directory
        self.limit = limit
        self._locks: dict[str, asyncio.Lock] = {}

    @staticmethod
    def key(engine: str, source: str) -> str:
        data = f"{BUILD_VERSION}\0{engine}\0{source}".encode()
        return hashlib.sha256(data).hexdigest()

    def _path(self, key: str) -> Path:
        return self.directory / f"{key}.pdf"

    def get(self, key: str) -> bytes | None:
        path = self._path(key)
        try:
            pdf = path.read_bytes()
        except FileNotFoundError:
            return None
        with contextlib.suppress(OSError):
            os.utime(path)  # the mtime is the last use
        return pdf

    def put(self, key: str, pdf: bytes) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self.directory / f"{key}.tmp"
        tmp.write_bytes(pdf)
        tmp.replace(self._path(key))
        self._trim()

    def _trim(self) -> None:
        files = sorted(self.directory.glob("*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True)
        for path in files[self.limit :]:
            path.unlink(missing_ok=True)

    async def get_or_build(
        self, engine: str, source: str, build: Callable[[], Awaitable[bytes]]
    ) -> tuple[bytes, bool]:
        """The PDF and whether it came from the cache; requests of one source build it once."""
        key = self.key(engine, source)
        if (pdf := self.get(key)) is not None:
            return pdf, True
        lock = self._locks.setdefault(key, asyncio.Lock())
        try:
            async with lock:
                if (pdf := self.get(key)) is not None:
                    return pdf, True
                pdf = await build()  # errors are not cached
                self.put(key, pdf)
                return pdf, False
        finally:
            if not lock.locked():
                self._locks.pop(key, None)


_cache: PdfCache | None = None


def get_cache() -> PdfCache:
    global _cache
    if _cache is None:
        _cache = PdfCache(get_env().data_dir / "cv-cache")
    return _cache
