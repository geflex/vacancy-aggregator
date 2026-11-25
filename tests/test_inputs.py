"""Spec 028 §3.5: a vacancy's input data parsed again gives the same vacancy (no browser).

The stored input data go through JSON, as in the database; the item a connector yields is built
from the same input data, so a refresh and a run can't disagree on unchanged pages.
"""

import dataclasses
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vacancy_aggregator.connectors import (
    geekjob,
    getmatch,
    habr,
    hh,
    hirehi,
    hirify,
    rvc,
    talanto,
)
from vacancy_aggregator.connectors.followed import Target, apply_followed, dump, load
from vacancy_aggregator.connectors.inputs import reparse
from vacancy_aggregator.connectors.telegram import TgPost
from vacancy_aggregator.connectors.telegram import to_vacancy as post_vacancy
from vacancy_aggregator.connectors.telegraph import from_inputs as article_from_inputs
from vacancy_aggregator.connectors.web_inputs import slim_html, web_inputs
from vacancy_aggregator.telegram_links import TelegramTarget
from vacancy_aggregator.vacancy import NormalizedVacancy

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)


def _read(platform: str, name: str) -> str:
    return (FIXTURES / platform / name).read_text(encoding="utf-8")


def _same(item: NormalizedVacancy | None) -> NormalizedVacancy:
    """`reparse` of the item's input data after a trip through JSON equals the item."""
    assert item is not None and item.inputs is not None
    again = reparse(json.loads(json.dumps(item.inputs)))
    assert again == item
    return item


def _without_inputs(item: NormalizedVacancy) -> NormalizedVacancy:
    return dataclasses.replace(item, inputs=None)


@pytest.mark.parametrize("vid", ["138858145", "138493506", "138856360"])
def test_hh(vid: str) -> None:
    _check_hh(vid, "search.html")


@pytest.mark.parametrize("vid", ["139550387", "139718943", "132524202", "139675003"])
def test_hh_magritte(vid: str) -> None:
    """Spec 035 §3.4: the new layout reparsed gives the same vacancy."""
    _check_hh(vid, "search-magritte.html")


def _check_hh(vid: str, search: str) -> None:
    card = next(c for c in hh.parse_cards(_read("hh", search)) if c.external_id == vid)
    html = _read("hh", f"vacancy-{vid}.html")
    item = _same(hh.from_inputs(web_inputs("hh", vid, html, card, NOW)))
    assert _without_inputs(item) == hh.to_vacancy(card, hh.parse_detail(html))
    assert item.inputs is not None and "<style" not in item.inputs["detail"]
    # A refresh: the card made of the stored vacancy, by its fields.
    stored = hh.Card(vid, card.title)
    assert _same(hh.from_inputs(web_inputs("hh", vid, html, stored, NOW))) == dataclasses.replace(
        item, inputs=web_inputs("hh", vid, html, stored, NOW)
    )


@pytest.mark.parametrize("vid", ["257334", "256057", "253328"])
def test_hirehi(vid: str) -> None:
    cards = hirehi.parse_cards(_read("hirehi", "list.html"))
    card = next(c for c in cards if c.external_id == vid)
    html = _read("hirehi", f"detail-{vid}.html")
    item = _same(hirehi.from_inputs(web_inputs("hirehi", vid, html, card, NOW)))
    assert _without_inputs(item) == hirehi.to_vacancy(vid, hirehi.parse_detail(html))
    # A refresh: the page alone (no card) parses to the same vacancy.
    _same(hirehi.from_inputs(web_inputs("hirehi", vid, html, None, NOW)))


def test_rvc() -> None:
    page = _read("rvc", "dom-python.html")
    card = rvc.parse_cards(page, NOW)[1]
    item = _same(rvc.from_inputs(web_inputs("rvc", card.external_id, page, card, NOW)))
    assert _without_inputs(item) == rvc.to_vacancy(card, rvc.parse_detail(page, NOW))
    assert item.published_at is not None
    stored = rvc.Card(card.masked_id, card.external_id, card.title, None)  # dates in fields
    _same(rvc.from_inputs(web_inputs("rvc", card.external_id, page, stored, NOW)))


@pytest.mark.parametrize("vid", ["1212647", "1273835", "1294593", "1321274"])
def test_hirify(vid: str) -> None:
    cards = hirify.parse_cards(_read("hirify", "list.html"), NOW)
    card = next(c for c in cards if c.external_id == vid)
    html = _read("hirify", f"detail-{vid}.html")
    item = _same(hirify.from_inputs(web_inputs("hirify", vid, html, card, NOW)))
    assert _without_inputs(item) == hirify.to_vacancy(card, hirify.parse_detail(html, NOW))


def test_relative_dates_use_the_fetch_time() -> None:
    """«3 дня назад» parsed again later gives the same date (§3.5)."""
    item = talanto.from_inputs(
        web_inputs("talanto", "x", _read("talanto", "detail-19671b73.html"), None, NOW)
    )
    assert item is not None and item.inputs is not None
    later = json.loads(json.dumps(item.inputs))
    assert reparse(later) == item


@pytest.mark.parametrize(
    ("module", "platform", "files", "now"),
    [
        (talanto, "talanto", ["detail-19671b73", "detail-222212c9", "closed-d09db42f"], True),
        (habr, "habr", ["detail-1000169306", "detail-1000169603", "archived"], False),
        (getmatch, "getmatch", ["detail-34287", "detail-35378", "archived"], False),
        (geekjob, "geekjob", ["detail-623b065bf2f5ad66cb3f39f5"], True),
    ],
)
def test_platforms_without_cards(module, platform: str, files: list[str], now: bool) -> None:
    for name in files:
        html = _read(platform, f"{name}.html")
        item = module.from_inputs(web_inputs(platform, name, html, None, NOW))
        if item is None:  # not a vacancy page (e.g. a closed one): None again
            assert (
                reparse(json.loads(json.dumps(web_inputs(platform, name, html, None, NOW)))) is None
            )
            continue
        _same(item)


def test_telegram_and_follow() -> None:
    target = TelegramTarget(username="belit_jobs")
    posts = [TgPost(id=10, date=NOW, text="Python dev https://hh.ru/vacancy/138858145", html="")]
    post = _same(post_vacancy(posts, target, is_group_chat=False, is_private=False))
    assert "tg.views" not in post.metadata

    card = next(
        c for c in hh.parse_cards(_read("hh", "search.html")) if c.external_id == "138858145"
    )
    html = _read("hh", "vacancy-138858145.html")
    data = hh.from_inputs(web_inputs("hh", "138858145", html, card, NOW))
    assert data is not None
    where = Target("hh", "138858145", "https://hh.ru/vacancy/138858145")
    followed = _same(apply_followed(post, data, where))
    assert followed.followed_url == where.url and followed.title == data.title
    assert "inputs" not in followed.raw["follow"]["data"]  # input data are kept apart

    # A re-read post takes the stored platform data from `raw`: only the post is parsed again.
    stored = load(dump(data))
    assert stored.inputs is None
    _same(apply_followed(post, stored, where))


def test_hirehi_follow() -> None:
    """Spec 005 §2: a post linking to HireHi takes the data from its page."""
    target = TelegramTarget(username="belit_jobs")
    posts = [
        TgPost(
            id=11,
            date=NOW,
            text="Python dev https://hirehi.ru/development/product-engineer-in-ground-transportation-257334",
            html="",
        )
    ]
    post = _same(post_vacancy(posts, target, is_group_chat=False, is_private=False))
    card = next(
        c for c in hirehi.parse_cards(_read("hirehi", "list.html")) if c.external_id == "257334"
    )
    html = _read("hirehi", "detail-257334.html")
    data = hirehi.from_inputs(web_inputs("hirehi", "257334", html, card, NOW))
    assert data is not None
    where = Target(
        "hirehi",
        "257334",
        "https://hirehi.ru/development/product-engineer-in-ground-transportation-257334",
    )
    followed = _same(apply_followed(post, data, where))
    assert followed.followed_url == where.url and followed.title == data.title


@pytest.mark.parametrize(
    "module",
    [hh, talanto, hirify, rvc, habr, getmatch, geekjob, hirehi],
    ids=lambda m: m.__name__,
)
def test_slim_pages_parse_the_same(module) -> None:
    """Styles, icons and code go (§3.5): every saved page still parses to the same data."""
    platform = module.__name__.rsplit(".", 1)[1]
    for path in sorted((FIXTURES / platform).glob("*.html")):
        html = path.read_text(encoding="utf-8")
        slim = slim_html(html)
        assert len(slim) < len(html)
        for parse in (module.parse_detail, module.parse_cards):
            dated = "now" in parse.__code__.co_varnames[: parse.__code__.co_argcount]
            args = (NOW,) if dated else ()
            assert parse(slim, *args) == parse(html, *args), (path.name, parse.__name__)


def test_telegraph() -> None:
    data = json.loads(_read("telegraph", "getpage.json"))
    _same(article_from_inputs({"parser": "telegraph", "fetched_at": NOW.isoformat(),
                                "path": "Some-Page-10-20", "data": data}))  # fmt: skip
