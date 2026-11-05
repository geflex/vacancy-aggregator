from datetime import UTC, datetime

from vacancy_aggregator.connectors.telegram import (
    TgPost,
    group_albums,
    in_target_topic,
    make_title,
    posts_to_vacancy,
)
from vacancy_aggregator.connectors.telegram_links import TelegramTarget

T0 = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)


def post(id: int, text: str = "", **kw) -> TgPost:
    return TgPost(id=id, date=T0, text=text, html=text, **kw)


def test_title_skips_hashtag_lines_and_decorations() -> None:
    text = "#vacancy #python\n\n🔥 **Senior Python Developer** 🔥\nКомпания: Acme"
    assert make_title(text) == "Senior Python Developer"
    assert make_title("") == "(без заголовка)"
    assert len(make_title("x" * 500)) == 160


def test_albums_are_grouped() -> None:
    posts = [post(12, "c"), post(11, "", grouped_id=7), post(10, "album text", grouped_id=7)]
    groups = group_albums(posts)
    assert [[p.id for p in g] for g in groups] == [[12], [10, 11]]


def test_vacancy_from_album_uses_first_post() -> None:
    target = TelegramTarget(username="belit_jobs", topic_id=1)
    group = [
        post(10, "Python dev #remote", views=100, author="@hr_anna", hashtags=["remote"]),
        post(11, "", views=120),
    ]
    vacancy = posts_to_vacancy(group, target, is_group_chat=True)
    assert vacancy is not None
    assert vacancy.external_id == "10"
    assert vacancy.url == "https://t.me/belit_jobs/10"
    assert vacancy.metadata == {
        "tg.views": 120,
        "tg.hashtags": ["#remote"],
        "tg.channel": "@belit_jobs",
        "tg.author": "@hr_anna",
        "contacts": ["@hr_anna"],
    }


def test_posts_without_text_are_skipped() -> None:
    assert posts_to_vacancy([post(1)], TelegramTarget(username="abcd"), is_group_chat=False) is None


def test_broadcast_channel_author_is_not_a_contact() -> None:
    vacancy = posts_to_vacancy(
        [post(1, "Job", author="@admin_of_channel")],
        TelegramTarget(username="abcd"),
        is_group_chat=False,
    )
    assert vacancy is not None and "contacts" not in vacancy.metadata


def test_topic_filter() -> None:
    general = post(1, "general")
    other = post(2, "other", forum_topic=True, topic_id=5)
    assert in_target_topic(general, TelegramTarget(username="abcd", topic_id=1))
    assert not in_target_topic(other, TelegramTarget(username="abcd", topic_id=1))
    assert in_target_topic(other, TelegramTarget(username="abcd", topic_id=5))
    assert not in_target_topic(general, TelegramTarget(username="abcd", topic_id=5))
    assert in_target_topic(other, TelegramTarget(username="abcd"))


def test_post_json_roundtrip() -> None:
    original = post(3, "x", edit_date=T0, grouped_id=9, hashtags=["a"])
    assert TgPost.from_json(original.to_json()) == original


def test_links_from_buttons_then_text() -> None:
    from telethon.tl.types import (
        InlineButtonTypeCallback,
        InlineButtonTypeUrl,
        KeyboardButton,
        KeyboardButtonRow,
        Message,
        MessageEntityTextUrl,
        MessageEntityUrl,
        PeerUser,
        ReplyInlineMarkup,
    )

    text = "🔥 Python dev https://example.com/a и подробнее"
    url_offset = len("🔥 Python dev ".encode("utf-16-le")) // 2  # entity offsets are UTF-16
    msg = Message(
        id=5,
        peer_id=PeerUser(1),
        date=T0,
        message=text,
        out=False,
        entities=[
            MessageEntityUrl(offset=url_offset, length=len("https://example.com/a")),
            MessageEntityTextUrl(offset=0, length=2, url="https://example.com/b"),
        ],
        reply_markup=ReplyInlineMarkup(
            rows=[
                KeyboardButtonRow(
                    buttons=[
                        KeyboardButton("Скрыть", InlineButtonTypeCallback(data=b"x")),
                        KeyboardButton(
                            "Откликнуться", InlineButtonTypeUrl("https://hh.ru/vacancy/1")
                        ),
                    ]
                )
            ]
        ),
    )
    post_ = TgPost.from_message(msg)
    assert post_.links[0] == "https://hh.ru/vacancy/1"  # buttons first
    assert set(post_.links) == {
        "https://hh.ru/vacancy/1",
        "https://example.com/a",
        "https://example.com/b",
    }
    assert not post_.outgoing


def test_bot_chat_vacancy_links_to_the_button_url() -> None:
    target = TelegramTarget(username="hh_jobs_bot")
    links = ["https://hh.ru/vacancy/1", "https://example.com"]
    vacancy = posts_to_vacancy(
        [post(7, "Python dev", links=links)], target, is_group_chat=False, is_private=True
    )
    assert vacancy is not None
    assert vacancy.url == "https://hh.ru/vacancy/1"
    assert vacancy.metadata["tg.links"] == links
    no_links = posts_to_vacancy([post(8, "Go dev")], target, is_group_chat=False, is_private=True)
    assert no_links is not None and no_links.url is None


def test_link_without_scheme_gets_one() -> None:
    """Telegram's auto-recognised links come without a scheme (spec 001 §8.3, B71)."""
    from telethon.tl.types import Message, MessageEntityUrl, PeerUser

    text = "Отклик: spec.godigital.rocks/r/63tcpx"
    msg = Message(
        id=1,
        peer_id=PeerUser(1),
        date=T0,
        message=text,
        out=False,
        entities=[MessageEntityUrl(offset=8, length=29)],
    )
    assert 'href="https://spec.godigital.rocks/r/63tcpx"' in TgPost.from_message(msg).html
