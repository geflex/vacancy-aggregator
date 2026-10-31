"""The built frontend is served at `/`; unknown API paths are 404, not the app's page."""

from pathlib import Path

import httpx

from vacancy_aggregator.api.app import create_app


async def test_spa_fallback(tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>app</title>")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    app = create_app(frontend_dist=tmp_path, sync_on_start=False)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        page = await client.get("/cv/variants/1")
        assert page.status_code == 200 and "<title>app</title>" in page.text
        assert (await client.get("/favicon.svg")).text == "<svg/>"
        for path in ("/api/no-such-route", "/api/cv/variants/1/nope", "/api"):
            assert (await client.get(path)).status_code == 404, path
