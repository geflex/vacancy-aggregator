"""rvc parsing/mapping on DOM snapshots of the rendered app (no browser, no network)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from vacancy_aggregator.connectors import rvc
from vacancy_aggregator.connectors.rvc import (
    parse_ago,
    parse_cards,
    parse_detail,
    parse_salary,
    search_url,
    to_vacancy,
)
from vacancy_aggregator.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "rvc"
# Python search, page 1: 15 cards, the second one opened in the side panel, pagination below.
PYTHON = (FIXTURES / "dom-python.html").read_text(encoding="utf-8")
# Back-end · Python preset: 8 cards, the first one shown in the panel.
BACKEND = (FIXTURES / "dom-backend-python.html").read_text(encoding="utf-8")
NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)


def test_cards() -> None:
    cards = parse_cards(PYTHON, NOW)
    assert len(cards) == 15
    assert len({c.external_id for c in cards}) == 15
    assert all(c.external_id.isdigit() and c.masked_id.endswith(c.external_id) for c in cards)
    assert all(c.published_at and c.published_at <= NOW for c in cards)
    assert cards[1].title == "Senior Spacecraft Mission Software Engineer"
    assert cards[1].url == (
        "https://app.rvc.global/vacancy/view/"
        "varda-space-industries-senior-spacecraft-mission-software-engineer-597899"
    )
    assert parse_cards("<html><body>nothing</body></html>", NOW) == []


def test_detail_in_side_panel() -> None:
    detail = parse_detail(PYTHON, NOW)
    assert detail is not None
    assert (detail["title"], detail["company"], detail["industry"]) == (
        "Senior Spacecraft Mission Software Engineer",
        "Varda Space Industries",
        "Aerospace",
    )
    assert (detail["arrangement"], detail["employment"], detail["track"]) == (
        "On-site",
        "Full Time",
        "IC",
    )
    assert detail["location"] == "United States of America"
    assert detail["salary"] == "$169k - $216k USD/yr"
    assert detail["skills"] == ["python", "docker", "kubernetes", "c++", "ansible"]
    assert detail["languages"] == ["English"]
    assert detail["published_at"] == NOW - timedelta(hours=1, minutes=44)
    assert "About Varda" in detail["description_html"]
    assert parse_detail("<html><body>list only</body></html>", NOW) is None


def test_vacancy_mapping() -> None:
    card = parse_cards(PYTHON, NOW)[1]
    v = to_vacancy(card, parse_detail(PYTHON, NOW))
    assert v.external_id == "597899" and v.url == card.url
    assert v.description_text and "<" not in v.description_text
    m = v.metadata
    assert m["company"] == "Varda Space Industries" and m["work_format"] == ["office"]
    assert m["employment"] == "full" and m["seniority"] == "senior"
    assert (m["salary_from"], m["salary_to"], m["salary_currency"], m["salary_period"]) == (
        169000,
        216000,
        "USD",
        "year",
    )
    assert m["skills"][0] == {"name": "python"}
    for key, value in m.items():
        validate_value(key, value)  # normalized fields have valid types/enums

    hud = to_vacancy(parse_cards(BACKEND, NOW)[0], parse_detail(BACKEND, NOW))
    assert hud.metadata["company"] == "HUD" and hud.metadata["work_format"] == ["remote"]
    assert hud.metadata["rvc.work_arrangement"] == "Worldwide Remote"


@pytest.mark.parametrize(
    ("text", "delta"),
    [
        ("2d 14h ago", timedelta(days=2, hours=14)),
        ("1h 44m ago", timedelta(hours=1, minutes=44)),
        ("3mo ago", timedelta(days=90)),
        ("just now", timedelta(0)),
    ],
)
def test_parse_ago(text: str, delta: timedelta) -> None:
    assert parse_ago(text, NOW) == NOW - delta


def test_parse_ago_rejects_other_text() -> None:
    assert parse_ago("Full Time", NOW) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$169k - $216k USD/yr", (169000, 216000, "USD", "year")),
        ("$103.2k - $146.8k USD/yr", (103200, 146800, "USD", "year")),
        ("€60k EUR/yr", (60000, None, "EUR", "year")),
        ("$40 - $60 USD/hr", (40, 60, "USD", "hour")),
        ("no salary", None),
    ],
)
def test_parse_salary(text: str, expected) -> None:
    s = parse_salary(text)
    if expected is None:
        assert s == {}
    else:
        assert (
            s["salary_from"],
            s["salary_to"],
            s["salary_currency"],
            s["salary_period"],
        ) == expected


def test_search_url() -> None:
    params = {"jobFunction": "Back-end Development", "workArrangement": ["FULLY_REMOTE", "HYBRID"],
              "includeWithoutSalary": True}  # fmt: skip
    assert search_url(params) == (
        "https://app.rvc.global/jobs?jobFunction=Back-end+Development"
        "&workArrangement=FULLY_REMOTE%2CHYBRID&includeWithoutSalary=true"
    )
    assert search_url({}) == "https://app.rvc.global/jobs"


def test_a_live_page_with_the_warning_banner_is_not_archived() -> None:
    # RVC shows «This posting may no longer be available.» above a full live vacancy (614446).
    html = (FIXTURES / "live-warning-565368.html").read_text(encoding="utf-8")
    detail = parse_detail(html, NOW)
    assert detail is not None and detail["archived"] is False
    assert detail["description_html"] and "GoodData" in detail["description_html"]
    card = parse_cards(PYTHON, NOW)[0]
    assert not to_vacancy(card, detail).is_archived


def test_a_gone_page_has_no_vacancy() -> None:
    # «Job no longer available» (HTTP 404): the panel is gone, so the status closes the vacancy.
    html = (FIXTURES / "gone-565368.html").read_text(encoding="utf-8")
    assert parse_detail(html, NOW) is None


def test_an_archived_page_without_vacancy_text_is_closed() -> None:
    # A 200 page of the same state: no description, only the message (no rendered sample yet).
    html = (
        '<div data-testid="desktop-job-detail">'
        '<h1 data-testid="detail-title">Job no longer available</h1>'
        "<p>The vacancy was closed or removed. New remote jobs are added every day.</p>"
        "</div>"
    )
    detail = parse_detail(html, NOW)
    assert detail is not None and detail["archived"]
    card = parse_cards(PYTHON, NOW)[0]
    assert to_vacancy(card, detail).is_archived


class FakeBanner:
    """A locator of the cookie button (`first` points to itself, like a real locator)."""

    def __init__(self, visible: bool) -> None:
        self.visible, self.first = visible, self

    async def is_visible(self) -> bool:
        return self.visible


class FakePage:
    def __init__(self, banner: FakeBanner) -> None:
        self.banner = banner

    def locator(self, selector: str) -> FakeBanner:
        assert selector == rvc.COOKIE_DECLINE
        return self.banner


async def test_a_visible_cookie_banner_is_clicked(monkeypatch) -> None:
    clicked = []

    async def fake_click(_page, locator) -> None:
        clicked.append(locator)

    monkeypatch.setattr(rvc, "click", fake_click)
    banner = FakeBanner(visible=True)
    await rvc.RvcConnector()._dismiss_cookies(FakePage(banner))
    assert clicked == [banner]


async def test_a_hidden_cookie_banner_is_not_reached(monkeypatch) -> None:
    async def fake_click(_page, _locator) -> None:
        raise AssertionError("a hidden banner must not be clicked")

    monkeypatch.setattr(rvc, "click", fake_click)
    await rvc.RvcConnector()._dismiss_cookies(FakePage(FakeBanner(visible=False)))


async def test_a_vanishing_cookie_banner_does_not_fail_the_run(monkeypatch) -> None:
    # `count()` was 1 for a banner that vanished mid-click: the bounding box waited 30 s.
    async def timeout(_page, _locator) -> None:
        raise rvc.PlaywrightTimeout("Locator.bounding_box: Timeout 30000ms exceeded")

    monkeypatch.setattr(rvc, "click", timeout)
    await rvc.RvcConnector()._dismiss_cookies(FakePage(FakeBanner(visible=True)))
