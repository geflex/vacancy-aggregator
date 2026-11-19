"""A 403 is either a site-wide block or one resource closed to us (spec 029 §4.4), no browser."""

import pytest

from vacancy_aggregator.connectors import browser
from vacancy_aggregator.connectors.base import UnavailableError
from vacancy_aggregator.connectors.browser import BlockedError


class FakeResponse:
    def __init__(self, status: int) -> None:
        self.status = status


class FakePage:
    """Only what `goto` reaches on a 403: the response, the title and the body text."""

    def __init__(self, *, status: int = 403, title: str = "", body: str = "") -> None:
        self.response, self._title, self._body = FakeResponse(status), title, body

    async def goto(self, url: str, wait_until: str | None = None) -> FakeResponse:
        return self.response

    async def title(self) -> str:
        return self._title

    async def evaluate(self, script: str) -> str:
        return self._body


async def test_a_403_with_the_site_own_page_is_unavailable() -> None:
    page = FakePage(title="HeadHunter", body="Вам недоступна эта вакансия")
    with pytest.raises(UnavailableError, match="страница недоступна"):
        await browser.goto(page, "https://hh.ru/vacancy/134273619", site="hh")


async def test_a_403_with_a_captcha_is_a_block() -> None:
    page = FakePage(body="Подтвердите, что вы не робот")
    with pytest.raises(BlockedError, match="капчу"):
        await browser.goto(page, "https://hh.ru/vacancy/134273619", site="hh")


async def test_a_403_without_any_content_is_a_block() -> None:
    page = FakePage()  # an empty 403: nothing says the site is up, so treat it as a block
    with pytest.raises(BlockedError):
        await browser.goto(page, "https://hh.ru/vacancy/134273619", site="hh")


async def test_451_is_always_a_block() -> None:
    page = FakePage(status=451, title="hh.ru", body="Доступ ограничен")
    with pytest.raises(BlockedError):
        await browser.goto(page, "https://hh.ru/vacancy/134273619", site="hh")
