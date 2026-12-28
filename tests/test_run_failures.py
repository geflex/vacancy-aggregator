"""Run failure diagnostics (spec 059)."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI

from vacancy_aggregator.api.deps import get_session
from vacancy_aggregator.api.routes import sources
from vacancy_aggregator.config import EnvSettings, parse_config
from vacancy_aggregator.connectors import browser, failures, rvc
from vacancy_aggregator.connectors.base import DEFAULT_OPTIONS, StoredVacancy
from vacancy_aggregator.connectors.failures import Failure, files_for
from vacancy_aggregator.runs.follow import one_vacancy_context


@pytest.fixture
def context(tmp_path, monkeypatch):
    env = EnvSettings(data_dir=tmp_path, save_failures=True)
    settings = parse_config(
        "keywords: [python]\nsources: [{id: rvc, platform: rvc}]", tmp_path / "settings.yaml"
    ).settings
    options = DEFAULT_OPTIONS.for_run(env, "rvc", 42, "schedule")
    ctx = one_vacancy_context(settings.sources[0], settings, env, options)
    page = Mock(
        url="https://app.rvc.global/jobs?job=123",
        content=AsyncMock(return_value="<script>raw()</script>"),
        screenshot=AsyncMock(return_value=b"PNG"),
        title=AsyncMock(return_value="Captcha"),
        evaluate=AsyncMock(return_value=""),
    )
    context = Mock(pages=[page], close=AsyncMock())
    monkeypatch.setattr(browser.runtime, "playwright", AsyncMock())
    monkeypatch.setattr(browser.runtime, "display", AsyncMock())
    monkeypatch.setattr(browser, "_launch", AsyncMock(return_value=context))
    return ctx, page


async def test_rvc_cookie_failure(context, tmp_path, monkeypatch):
    ctx, page = context
    error = RuntimeError("cookie banner")
    monkeypatch.setattr(rvc, "open_start", AsyncMock())
    connector = rvc.RvcConnector()
    monkeypatch.setattr(connector, "_dismiss_cookies", AsyncMock(side_effect=error))
    with pytest.raises(RuntimeError) as caught:
        await connector.fetch_one(ctx, StoredVacancy("1", None, "dev", {"masked_id": "123"}))
    assert caught.value is error
    await ctx.options.save_error(error)
    (directory,) = (tmp_path / "failures/rvc").iterdir()
    assert directory.name.endswith("-42")
    files = files_for(tmp_path, "rvc", 42)
    assert files["page.html"].read_text() == "<script>raw()</script>"
    assert files["screenshot.png"].read_bytes() == b"PNG"
    page.screenshot.assert_awaited_once_with(full_page=True)
    assert json.loads(files["meta.json"].read_text()) == {
        "source": "rvc",
        "run_id": 42,
        "trigger": "schedule",
        "url": page.url,
        "error_type": "RuntimeError",
        "error": "cookie banner",
        "status": None,
    }


async def test_captcha_keeps_status_and_screenshot_without_html(context, tmp_path):
    ctx, page = context
    page.content.side_effect = RuntimeError("DOM unavailable")
    with pytest.raises(browser.BlockedError):
        async with browser.browser_context(ctx):
            handlers = dict(call.args for call in page.on.call_args_list)
            handlers["response"](Mock(frame=page.main_frame, status=403))
            await browser.check_not_blocked(page)
    files = files_for(tmp_path, "rvc", 42)
    assert set(files) == {"meta.json", "screenshot.png"}
    assert json.loads(files["meta.json"].read_text())["status"] == 403


async def test_dump_error_does_not_change_exception(context, tmp_path):
    ctx, _ = context
    (tmp_path / "failures").touch()
    error = ValueError("original")
    with pytest.raises(ValueError) as caught:
        async with browser.browser_context(ctx):
            raise error
    assert caught.value is error


async def test_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("VA_SAVE_FAILURES", "false")
    options = DEFAULT_OPTIONS.for_run(EnvSettings(data_dir=tmp_path), "tg", 1, "manual")
    await options.save_error(RuntimeError("Telegram"))
    assert options.failure is None and not (tmp_path / "failures").exists()


async def test_retention_and_downloads(tmp_path, monkeypatch):
    monkeypatch.setattr(failures, "KEEP", 1)
    for source, number in [("a", 1), ("b", 2), ("a", 11)]:
        await Failure(tmp_path, source, number, "refresh").capture(
            ValueError("bad"),
            page=Mock(
                url="https://example.org",
                content=AsyncMock(return_value="<script/>"),
                screenshot=AsyncMock(return_value=b"PNG"),
            ),
        )
    assert not files_for(tmp_path, "a", 1)
    assert files_for(tmp_path, "b", 2)
    directory = files_for(tmp_path, "a", 11)["meta.json"].parent
    (directory / "other").touch()
    (directory / "response.txt").symlink_to(directory / "other")
    app = FastAPI()
    app.include_router(sources.router)
    app.dependency_overrides[get_session] = lambda: Mock(
        get=AsyncMock(return_value=SimpleNamespace(source_id="a"))
    )
    monkeypatch.setattr(sources, "get_env", lambda: EnvSettings(data_dir=tmp_path))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/runs/1/failure")).json() == {"url": None, "files": []}
        url = "/runs/11/failure"
        assert (await client.get(url)).json() == {
            "url": "https://example.org",
            "files": ["meta.json", "page.html", "screenshot.png"],
        }
        for name in ("other", "response.txt", "missing"):
            assert (await client.get(f"{url}/{name}")).status_code == 404
        html = await client.get(f"{url}/page.html")
        assert html.content == b"<script/>"
        assert html.headers["content-disposition"].startswith("attachment")
        assert html.headers["x-content-type-options"] == "nosniff"
        png = await client.get(f"{url}/screenshot.png")
        assert png.headers["content-type"] == "image/png"
