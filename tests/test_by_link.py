"""Adding a vacancy by a link (spec 023): recognizing links, page keys, settings sources."""

from pathlib import Path

import httpx
import pytest

from vacancy_aggregator.config import parse_config
from vacancy_aggregator.connectors.telegram_links import (
    TelegramPost,
    TelegramTarget,
    parse_post_link,
)
from vacancy_aggregator.domain.same_page import page_keys, post_url_of
from vacancy_aggregator.runs.by_link import (
    LinkRef,
    parse_link,
    resolve_link,
    settings_source,
    settings_sources,
)

HH = "https://hh.ru/vacancy/123"
RVC = "https://app.rvc.global/vacancy/view/torrero-python-614446"
P, T = TelegramPost, TelegramTarget
OUT = "https://api.rvc.global/r/out/448aaace-a470-45d7-a124-2b9cb95b2574"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://t.me/python_jobs/123", P(T(username="python_jobs"), 123)),
        ("t.me/s/python_jobs/123?single", P(T(username="python_jobs"), 123)),
        ("https://telegram.me/Python_Jobs/5/", P(T(username="Python_Jobs"), 5)),
        # a post in a forum topic: the topic does not matter, a post id is unique in the chat
        ("https://t.me/belit_jobs/1/9876", P(T(username="belit_jobs"), 9876)),
        ("https://t.me/c/1234567890/15", P(T(chat_id=1234567890), 15)),
        ("https://t.me/c/1234567890/4/15", P(T(chat_id=1234567890), 15)),
        ("https://t.me/python_jobs", None),  # a chat, not a post
        ("https://t.me/+AbCdEf123", None),
        ("https://t.me/joinchat/AbC/1", None),
        ("https://example.com/python_jobs/1", None),
    ],
)  # fmt: skip
def test_parse_post_link(url: str, expected: TelegramPost | None) -> None:
    assert parse_post_link(url) == expected


def test_post_key_and_urls() -> None:
    post = parse_post_link("https://t.me/s/Python_Jobs/7")
    assert post is not None
    assert post.key == "telegram:python_jobs/7"
    assert post.url == "https://t.me/Python_Jobs/7"
    assert post.chat_url == "https://t.me/Python_Jobs"
    private = parse_post_link("https://t.me/c/42/3/8")
    assert private is not None
    assert (private.key, private.url) == ("telegram:c/42/8", "https://t.me/c/42/8")
    assert post_url_of(private.key) == "https://t.me/c/42/8"
    assert post_url_of("hh:1") is None


@pytest.mark.parametrize(
    ("url", "platform", "key", "canonical"),
    [
        ("https://spb.hh.ru/vacancy/123?from=tg", "hh", "hh:123", HH),
        (" https://career.habr.com/vacancies/1000169604?utm_source=tg ", "habr",
         "habr:1000169604", "https://career.habr.com/vacancies/1000169604"),
        (RVC, "rvc", "rvc:614446", RVC),
        ("https://telegra.ph/AI-Engineer-10-26", "telegraph", "telegraph:AI-Engineer-10-26",
         "https://telegra.ph/AI-Engineer-10-26"),
        ("https://t.me/python_jobs/123", "telegram", "telegram:python_jobs/123",
         "https://t.me/python_jobs/123"),
    ],
)  # fmt: skip
def test_parse_link(url: str, platform: str, key: str, canonical: str) -> None:
    ref = parse_link(url)
    assert ref is not None
    assert (ref.platform, ref.key, ref.url) == (platform, key, canonical)


@pytest.mark.parametrize(
    "url", ["https://hh.ru/search/vacancy?text=python", "https://example.com/job/1", OUT, "x"]
)
def test_parse_link_not_recognized(url: str) -> None:
    assert parse_link(url) is None  # a redirect is recognized only after expanding it


async def test_resolve_redirect() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        to = {OUT: RVC, OUT + "0": "https://example.com/x", OUT + "1": "https://t.me/a_chat/1"}
        return httpx.Response(302, headers={"location": to[str(request.url)]})

    transport = httpx.MockTransport(respond)
    ref = await resolve_link(OUT, transport)
    assert ref is not None
    assert (ref.platform, ref.key) == ("rvc", "rvc:614446")
    assert await resolve_link(OUT + "0", transport) is None  # leads to another site
    assert await resolve_link(OUT + "1", transport) is None  # only platform pages
    assert await resolve_link("https://example.com/x", transport) is None  # no request


def test_page_keys() -> None:
    follow = {"follow": {"target": "hh:5"}}
    assert page_keys("hh", "5", HH, None, None) == {"hh:5"}
    assert page_keys("telegram", "7", "https://t.me/Jobs_Chan/7", None, None) == {
        "telegram:jobs_chan/7"
    }
    # a post with the data of the platform vacancy it links to (spec 005)
    assert page_keys("telegram", "7", "https://t.me/Jobs_Chan/7", follow, HH) == {
        "telegram:jobs_chan/7",
        "hh:5",
    }
    assert page_keys("telegram", "7", "https://t.me/Jobs_Chan/7", follow, None) == {
        "telegram:jobs_chan/7"
    }  # the link failed to open: not that vacancy's data
    added = {"by_link": {"link": "https://t.me/jobs_chan/7"}} | follow
    assert page_keys("manual", "telegram:jobs_chan/7", None, added, HH) == {
        "telegram:jobs_chan/7",
        "hh:5",
    }
    assert page_keys("manual", "4f0c…", None, None, None) == set()  # created from scratch


SETTINGS = parse_config(
    """
keywords: [python]
sources:
  - {id: hh_main, platform: hh}
  - {id: hh_light, platform: hh, block_resources: true}
  - {id: tg_a, platform: telegram, url: "https://t.me/chan_a"}
  - {id: tg_b, platform: telegram, url: "https://t.me/Chan_B/3"}
""",
    Path("s.yaml"),
).settings


def _ids(ref: LinkRef) -> list[str]:
    return [s.id for s in settings_sources(SETTINGS, ref)]


def test_settings_sources() -> None:
    hh, habr = parse_link(HH), parse_link("https://career.habr.com/vacancies/1")
    post = parse_link("https://t.me/chan_b/10")
    other_chat = parse_link("https://t.me/chan_c/10")
    assert hh and habr and post and other_chat
    assert _ids(hh) == ["hh_main", "hh_light"]
    assert _ids(habr) == []  # no sources: the global settings
    assert _ids(post) == ["tg_b", "tg_a"]  # the chat's own source first
    assert _ids(other_chat) == ["tg_a", "tg_b"]
    assert settings_source(SETTINGS, hh, None).id == "hh_main"  # type: ignore[union-attr]
    assert settings_source(SETTINGS, hh, "hh_light").id == "hh_light"  # type: ignore[union-attr]
    assert settings_source(SETTINGS, hh, "removed").id == "hh_main"  # type: ignore[union-attr]
    assert settings_source(SETTINGS, habr, None) is None
