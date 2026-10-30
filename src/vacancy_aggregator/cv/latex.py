"""LaTeX → PDF with LuaLaTeX (spec 010 §2, §9; plan §4).

Each build runs in its own temporary directory, without shell escape, with a timeout; builds go
one at a time.
"""

import asyncio
import shutil
import tempfile
from pathlib import Path

TIMEOUT_S = 60.0
_lock = asyncio.Lock()


class LatexError(Exception):
    """The source does not build; `log` — the tail of LuaLaTeX's log."""

    def __init__(self, message: str, log: str = "") -> None:
        self.log = log
        super().__init__(message)


def available() -> bool:
    return shutil.which("lualatex") is not None


def log_tail(log: str, lines: int = 25) -> str:
    """From the first error (`! …`) on, or the last lines."""
    rows = log.splitlines()
    start = next((i for i, row in enumerate(rows) if row.startswith("!")), None)
    if start is not None:
        return "\n".join(rows[start : start + lines])
    return "\n".join(rows[-lines:])


async def build(source: str, timeout_s: float = TIMEOUT_S) -> bytes:
    lualatex = shutil.which("lualatex")
    if lualatex is None:
        raise LatexError("LuaLaTeX не установлен — LaTeX-шаблоны недоступны")
    async with _lock:
        with tempfile.TemporaryDirectory(prefix="va-cv-") as tmp:
            workdir = Path(tmp)
            (workdir / "cv.tex").write_text(source, "utf-8")
            process = await asyncio.create_subprocess_exec(
                lualatex,
                "-interaction=nonstopmode",
                "-halt-on-error",
                "-no-shell-escape",
                "cv.tex",
                cwd=workdir,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                await asyncio.wait_for(process.wait(), timeout_s)
            except TimeoutError:
                process.kill()
                await process.wait()
                raise LatexError(f"LuaLaTeX не уложился в {timeout_s:.0f} с") from None
            pdf = workdir / "cv.pdf"
            if process.returncode != 0 or not pdf.is_file():
                log_file = workdir / "cv.log"
                log = log_file.read_text("utf-8", errors="replace") if log_file.is_file() else ""
                raise LatexError("ошибка сборки LaTeX", log_tail(log))
            return pdf.read_bytes()
