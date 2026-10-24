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
