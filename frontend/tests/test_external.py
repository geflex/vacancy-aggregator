"""Spec 058. Run with Vite on 127.0.0.1:5196 and `uv run pytest frontend/tests`."""

from urllib.parse import urlsplit

import pytest
from patchright.sync_api import TimeoutError as BrowserTimeout
from patchright.sync_api import expect, sync_playwright

BASE = "http://127.0.0.1:5196"
PAGE = BASE + "/tests/external.html"
ENTRY = dict(
    id=8,
    platform="hh",
    name="Published",
    link="https://example.org/cv",
    variant_id=2,
    snapshot_id=7,
)


@pytest.fixture
def page():
    responses = {
        "/api/llm": {"commands": []},
        "/api/cv/variants": [
            dict(id=2, name="Working", lang="ru", errors=0),
            dict(id=3, name="Original", lang="ru", errors=0),
        ],
        "/api/cv/snapshots": [
            dict(id=7, name="Frozen", variant={"id": 3}, lang="ru", created_at="2026-12-01"),
        ],
        "/api/cv/external": [ENTRY, ENTRY | dict(id=9, name="Draft", snapshot_id=None)],
        "/api/vacancies/5": dict(platform="hh", company_applications_list=[]),
        "/api/vacancies/5/cv-matches": dict(variants=[], documents=[], snapshots=[]),
    }
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_default_timeout(15_000)
        page.on("pageerror", lambda error: print(error))
        page.route(
            BASE + "/api/**",
            lambda route: route.fulfill(json=responses.get(urlsplit(route.request.url).path, [])),
        )
        yield page
        browser.close()


def test_apply(page):
    with page.expect_request("**/api/cv/external?platform=hh"):
        page.goto(PAGE + "?apply")
    page.get_by_role("combobox", name="Резюме").click()
    expect(page.get_by_role("option").first).to_have_text("Published")
    expect(page.get_by_role("option", name="Draft")).to_be_disabled()
    page.get_by_role("option", name="Published").click()
    with page.expect_request("**/api/vacancies/5/application") as submitted:
        page.get_by_role("button", name="Откликнуться").click()
    data = submitted.value.post_data
    assert 'name="cv_snapshot_id"\r\n\r\n7\r\n' in data
    assert 'name="cv_variant_id"' not in data


def test_edit(page):
    page.goto(PAGE)
    page.get_by_role("button", name="hh.ru: Published").click()
    expect(page.get_by_role("combobox", name="Платформа")).to_be_disabled()
    expect(page.get_by_text("Снимок привязан к другому варианту")).to_be_visible()
    page.get_by_role("combobox", name="Вариант", exact=True).click()
    expect(page.get_by_role("option").first).to_have_text("Original")
    page.get_by_role("option", name="Original").click()
    expect(page.get_by_text("Снимок привязан к другому варианту")).to_be_hidden()
    with page.expect_request("**/api/cv/external/8") as saved:
        page.get_by_role("button", name="Сохранить").click()
    assert saved.value.method == "PATCH"
    assert saved.value.post_data_json == dict(
        name=ENTRY["name"], link=ENTRY["link"], variant_id=3, snapshot_id=7
    )


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="#334: stale directory")
def test_created_entry_replaces_draft(page):
    entries = []

    def directory(route):
        if route.request.method == "POST":
            entries.append(route.request.post_data_json | {"id": 10})
            route.fulfill(json=entries[0])
        else:
            route.fulfill(json=entries)

    page.route(BASE + "/api/cv/external", directory)
    page.goto(PAGE)
    expect(page.get_by_text("Внешних резюме пока нет.")).to_be_visible()
    page.get_by_role("button", name="Создать").click()
    page.get_by_role("textbox", name="Название").fill("Backend")
    with page.expect_response(BASE + "/api/cv/external"):
        page.get_by_role("button", name="Сохранить").click()
    assert entries[0]["name"] == "Backend"
    expect(page.get_by_role("button", name="hh.ru: Backend")).to_be_visible()


class DuplicateOptionsError(Exception):
    pass


@pytest.mark.parametrize("snapshot_id", [7, None])
@pytest.mark.xfail(
    strict=True, raises=DuplicateOptionsError, reason="#341: duplicate option values"
)
def test_same_snapshot_does_not_break_form(page, snapshot_id):
    entries = [ENTRY | dict(id=i, name=f"CV {i}", snapshot_id=snapshot_id) for i in (1, 2)]
    page.route(BASE + "/api/cv/external?platform=hh", lambda route: route.fulfill(json=entries))
    with page.expect_response(BASE + "/api/cv/external?platform=hh"):
        page.goto(PAGE + "?apply")
    try:
        page.get_by_role("combobox", name="Резюме").click(timeout=5000)
        expect(page.get_by_role("option", name="Frozen")).to_be_visible()
    except (AssertionError, BrowserTimeout):
        error = page.locator("body").get_attribute("data-render-error") or ""
        if "Duplicate options are not supported" in error:
            raise DuplicateOptionsError(error) from None
        raise
