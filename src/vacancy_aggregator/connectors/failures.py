"""Local diagnostics for a single run (spec 059). Never export browser session state."""

import asyncio
import json
import logging
import re
import shutil
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx
from patchright.async_api import Page

log = logging.getLogger(__name__)
KEEP = 20
FILES = ("meta.json", "page.html", "screenshot.png", "response.txt")
_NAME = re.compile(r"\d{8}T\d{12}Z-\d+")


def _directories(root: Path) -> list[Path]:
    if root.is_symlink() or not root.is_dir():
        return []
    return sorted(
        p for p in root.iterdir() if _NAME.fullmatch(p.name) and not p.is_symlink() and p.is_dir()
    )


def files_for(data_dir: Path, source: str, run_id: int) -> dict[str, Path]:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", source):
        return {}
    for directory in reversed(_directories(data_dir / "failures" / source)):
        if directory.name.endswith(f"-{run_id}"):
            return {
                name: path
                for name in FILES
                if not (path := directory / name).is_symlink() and path.is_file()
            }
    return {}


@dataclass
class Failure:
    data_dir: Path
    source: str
    run_id: int
    trigger: str
    saved: bool = False

    async def capture(
        self,
        exc: Exception,
        url: str | None = None,
        *,
        page: Page | None = None,
        status: int | None = None,
        response: httpx.Response | None = None,
    ) -> None:
        """Keep the first failure, before a caller can replace it with a generic error."""
        if self.saved:
            return
        try:
            if page is not None:
                url = page.url
            if isinstance(exc, httpx.HTTPStatusError):
                response = exc.response
            if response is not None:
                status, url = response.status_code, str(response.url)
            elif isinstance(exc, httpx.HTTPError):
                with suppress(RuntimeError):  # Some transport errors have no request.
                    url = str(exc.request.url)
            root = self.data_dir / "failures" / self.source
            if root.is_symlink() or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", self.source):
                return
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            directory = root / f"{stamp}-{self.run_id}"
            directory.mkdir(mode=0o700, parents=True)
            self.saved = True
            meta = dict(
                source=self.source,
                run_id=self.run_id,
                trigger=self.trigger,
                url=url,
                status=status,
                error_type=type(exc).__name__,
                error=str(exc),
            )
            (directory / "meta.json").write_text(
                json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            for old in _directories(root)[:-KEEP]:
                shutil.rmtree(old, ignore_errors=True)
            if response is not None:
                (directory / "response.txt").write_bytes(response.content)
            if page is not None:
                try:
                    html = await asyncio.wait_for(page.content(), timeout=5)
                    (directory / "page.html").write_text(html, encoding="utf-8")
                except Exception:
                    log.warning("Cannot save HTML for run %s", self.run_id, exc_info=True)
                png = await asyncio.wait_for(page.screenshot(full_page=True), timeout=10)
                (directory / "screenshot.png").write_bytes(png)
        except Exception:
            log.warning("Cannot save failure context for run %s", self.run_id, exc_info=True)
