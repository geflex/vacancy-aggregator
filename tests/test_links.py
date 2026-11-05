"""Links without a scheme in descriptions (spec 001 §8.3, B71)."""

import pytest

from vacancy_aggregator.api.routes.vacancies import sanitize_html
from vacancy_aggregator.connectors.htmltext import absolute_href, fix_hrefs


@pytest.mark.parametrize(
    ("href", "fixed"),
    [
        ("spec.godigital.rocks/r/63tcpx", "https://spec.godigital.rocks/r/63tcpx"),
        ("hh.ru", "https://hh.ru"),
        ("hh.ru:8080/x?a=1", "https://hh.ru:8080/x?a=1"),
        ("сайт.рф/путь", "https://сайт.рф/путь"),
        ("info@sapiens.solutions", "mailto:info@sapiens.solutions"),
        ("https://x.ru/a", "https://x.ru/a"),
        ("mailto:a@b.ru", "mailto:a@b.ru"),
        ("tg://resolve?domain=x", "tg://resolve?domain=x"),
        ("/vacancies/1", "/vacancies/1"),
        ("#top", "#top"),
        ("foo", None),
        ("1.2.3.4", None),
    ],
)
def test_absolute_href(href: str, fixed: str | None) -> None:
    assert absolute_href(href) == fixed


def test_sanitize_adds_scheme_and_drops_bad_links() -> None:
    html = (
        '<a href="spec.godigital.rocks/r/63tcpx">spec.godigital.rocks/r/63tcpx</a>'
        '<a href="info@sapiens.solutions">почта</a><a href="foo">foo</a>'
        '<a href="javascript:alert(1)">x</a>'
    )
    out = sanitize_html(html)
    assert out is not None
    assert 'href="https://spec.godigital.rocks/r/63tcpx"' in out
    assert 'href="mailto:info@sapiens.solutions"' in out
    assert 'href="foo"' not in out and "javascript" not in out


def test_fix_hrefs_keeps_entities_and_unfixable() -> None:
    html = '<a href="hh.ru/v?a=1&amp;b=2">hh</a> <a href="foo">foo</a>'
    assert fix_hrefs(html) == '<a href="https://hh.ru/v?a=1&amp;b=2">hh</a> <a href="foo">foo</a>'
