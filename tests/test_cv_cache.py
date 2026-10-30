"""PDF cache by source (spec 011 §2)."""

import asyncio
import os

import pytest

from vacancy_aggregator.cv.cache import PdfCache


async def test_hit_after_build(tmp_path) -> None:
    cache = PdfCache(tmp_path)
    calls = []

    async def build() -> bytes:
        calls.append(1)
        return b"%PDF-1"

    assert await cache.get_or_build("latex", "src", build) == (b"%PDF-1", False)
    assert await cache.get_or_build("latex", "src", build) == (b"%PDF-1", True)
    assert len(calls) == 1
    # Survives a new instance (a restart of the API).
    assert await PdfCache(tmp_path).get_or_build("latex", "src", build) == (b"%PDF-1", True)
    # Another source, another engine — another build.
    await cache.get_or_build("latex", "src2", build)
    await cache.get_or_build("html", "src", build)
    assert len(calls) == 3


async def test_errors_are_not_cached(tmp_path) -> None:
    cache = PdfCache(tmp_path)

    async def fail() -> bytes:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await cache.get_or_build("latex", "src", fail)
    assert not list(tmp_path.glob("*.pdf"))


async def test_concurrent_requests_build_once(tmp_path) -> None:
    cache = PdfCache(tmp_path)
    calls = []

    async def build() -> bytes:
        calls.append(1)
        await asyncio.sleep(0.05)
        return b"%PDF"

    results = await asyncio.gather(*(cache.get_or_build("latex", "s", build) for _ in range(3)))
    assert len(calls) == 1
    assert sorted(hit for _, hit in results) == [False, True, True]


async def test_least_recently_used_go_over_limit(tmp_path) -> None:
    cache = PdfCache(tmp_path, limit=2)

    async def build() -> bytes:
        return b"%PDF"

    for i, source in enumerate(["a", "b"]):
        await cache.get_or_build("latex", source, build)
        path = tmp_path / f"{cache.key('latex', source)}.pdf"
        os.utime(path, (1000 + i, 1000 + i))
    await cache.get_or_build("latex", "a", build)  # used: newer than "b"
    await cache.get_or_build("latex", "c", build)
    left = {p.stem for p in tmp_path.glob("*.pdf")}
    assert left == {cache.key("latex", "a"), cache.key("latex", "c")}
