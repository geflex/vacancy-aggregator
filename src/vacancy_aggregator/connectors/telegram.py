"""Telegram channels, forum topics and bot chats via MTProto from a user account (plan §4.5)."""

import contextlib
import json
import re
from collections.abc import AsyncIterator, Iterable
from dataclasses import asdict, dataclass, field, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from telethon import TelegramClient, errors
from telethon.extensions import html as tg_html
from telethon.sessions import StringSession
from telethon.tl.types import (
    Message,
    MessageEntityTextUrl,
    MessageEntityUrl,
    PeerChannel,
    User,
)

from vacancy_aggregator.config import EnvSettings
from vacancy_aggregator.config.models import TelegramSource
from vacancy_aggregator.connectors.base import (
    Connector,
    ConnectorError,
    NormalizedVacancy,
    RunContext,
    StoredVacancy,
    source_as,
)
from vacancy_aggregator.connectors.htmltext import fix_hrefs
from vacancy_aggregator.telegram_links import (
    InvalidTelegramLink,
    TelegramTarget,
    parse_telegram_link,
)
from vacancy_aggregator.vacancy import Inputs

GENERAL_TOPIC_ID = 1
_TITLE_DECOR_RE = re.compile(r"[*_`~|>\[\]]|[\U0001F000-\U0001FAFF☀-➿️‍]")
_HASHTAG_ONLY_RE = re.compile(r"^(?:\s*#\w+)+\s*$")
_TITLE_MAX = 160


def session_path(env: EnvSettings) -> Path:
    return env.data_dir / "telegram.session.txt"


def make_client(env: EnvSettings, session: str = "") -> TelegramClient:
    if not env.telegram_api_id or not env.telegram_api_hash:
        raise ConnectorError("Telegram: задайте TELEGRAM_API_ID и TELEGRAM_API_HASH в .env")
    return TelegramClient(
        StringSession(session),
        env.telegram_api_id,
        env.telegram_api_hash.get_secret_value(),
        flood_sleep_threshold=60,  # sleep through short FloodWaits, fail on long ones
        # Only the history is read (spec 036 §4.4): no updates, so no update state on the wire.
        receive_updates=False,
    )


def save_session(env: EnvSettings, client: TelegramClient) -> Path:
    path = session_path(env)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(client.session.save(), encoding="utf-8")
    path.chmod(0o600)
    return path


@dataclass
class TgPost:
    """The part of a Telegram message we use; also the JSON format of test fixtures."""

    id: int
    date: datetime
    text: str
    html: str
    edit_date: datetime | None = None
    grouped_id: int | None = None
    author: str | None = None  # sender @username in groups
    forum_topic: bool = False  # reply header says the message belongs to a non-General topic
    topic_id: int | None = None
    hashtags: list[str] = field(default_factory=list)
    outgoing: bool = False  # sent by our account (in a bot chat: our commands, not vacancies)
    links: list[str] = field(default_factory=list)  # URL buttons first, then links in the text

    @classmethod
    def from_message(cls, msg: Message) -> "TgPost":
        text = msg.message or ""
        reply = msg.reply_to
        forum_topic = bool(getattr(reply, "forum_topic", False))
        topic_id = None
        if forum_topic:
            topic_id = getattr(reply, "reply_to_top_id", None) or reply.reply_to_msg_id
        sender = msg.sender
        author = getattr(sender, "username", None) if sender is not None else None
        return cls(
            id=msg.id,
            date=msg.date,
            text=text,
            html=fix_hrefs(tg_html.unparse(text, msg.entities or [])),
            edit_date=msg.edit_date,
            grouped_id=msg.grouped_id,
            author=f"@{author}" if author else None,
            forum_topic=forum_topic,
            topic_id=topic_id,
            hashtags=re.findall(r"#(\w+)", text),
            outgoing=bool(msg.out),
            links=_links(msg),
        )

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        for key in ("date", "edit_date"):
            if data[key] is not None:
                data[key] = data[key].isoformat()
        return data

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "TgPost":
        known = {f.name for f in fields(cls)}  # older fixtures have `views` (spec 028 §3.1)
        data = {k: v for k, v in data.items() if k in known}
        for key in ("date", "edit_date"):
            if data.get(key):
                data[key] = datetime.fromisoformat(data[key])
        return cls(**data)


def _button_url(button: Any) -> str | None:
    # Layer 220+: KeyboardButton(type=InlineButtonTypeUrl(url)); older layers: KeyboardButtonUrl.
    return getattr(button, "url", None) or getattr(getattr(button, "type", None), "url", None)


def _links(msg: Message) -> list[str]:
    urls = [
        url
        for row in getattr(msg.reply_markup, "rows", None) or []
        for button in row.buttons
        if (url := _button_url(button))
    ]
    for entity, text in msg.get_entities_text():
        if isinstance(entity, MessageEntityTextUrl):
            urls.append(entity.url)
        elif isinstance(entity, MessageEntityUrl):
            urls.append(text)
    return list(dict.fromkeys(urls))


def make_title(text: str) -> str:
    for line in text.splitlines():
        if not line.strip() or _HASHTAG_ONLY_RE.match(line):
            continue
        title = _TITLE_DECOR_RE.sub("", line).strip(" -—–:•·")
        title = re.sub(r"\s+", " ", title)
        if title:
            return title if len(title) <= _TITLE_MAX else title[: _TITLE_MAX - 1] + "…"
    return "(без заголовка)"


def group_albums(posts: Iterable[TgPost]) -> list[list[TgPost]]:
    """Album parts share grouped_id; return groups ordered newest first, parts oldest first."""
    groups: dict[Any, list[TgPost]] = {}
    for post in posts:
        key = ("album", post.grouped_id) if post.grouped_id else ("post", post.id)
        groups.setdefault(key, []).append(post)
    result = [sorted(g, key=lambda p: p.id) for g in groups.values()]
    return sorted(result, key=lambda g: g[0].id, reverse=True)


class TelegramInputs(Inputs):
    posts: list[dict[str, Any]]
    target: dict[str, Any]
    is_group_chat: bool
    is_private: bool


def posts_to_vacancy(
    group: list[TgPost], target: TelegramTarget, *, is_group_chat: bool, is_private: bool = False
) -> NormalizedVacancy[TelegramInputs] | None:
    """`is_private`: a chat with a bot (or a person): no public post links (spec §3.3)."""
    texts = [p for p in group if p.text.strip()]
    if not texts:
        return None
    first = group[0]
    text = "\n\n".join(p.text for p in texts)
    html = "<br><br>".join(p.html for p in texts)
    edit_dates = [p.edit_date for p in group if p.edit_date]
    hashtags = list(dict.fromkeys(h for p in group for h in p.hashtags))
    links = list(dict.fromkeys(link for p in group for link in p.links))
    metadata: dict[str, Any] = {
        "tg.hashtags": [f"#{h.lower()}" for h in hashtags] or None,
        "tg.channel": f"@{target.username}" if target.username else None,
        "tg.author": first.author,
        "tg.links": links or None,
    }
    # In group chats (forums) the post author is usually the recruiter.
    if is_group_chat and first.author:
        metadata["contacts"] = [first.author]
    return NormalizedVacancy(
        external_id=str(first.id),
        title=make_title(text),
        url=(links[0] if links else None) if is_private else target.post_url(first.id),
        description_text=text,
        description_html=html.replace("\n", "<br>"),
        published_at=first.date,
        metadata={k: v for k, v in metadata.items() if v is not None},
        raw={
            "posts": [p.to_json() for p in group],
            "edit_date": max(edit_dates).isoformat() if edit_dates else None,
        },
    )


def post_inputs(
    group: list[TgPost], target: TelegramTarget, *, is_group_chat: bool, is_private: bool
) -> TelegramInputs:
    """Input data of a post (spec 028 §3.5): its messages and how they were read."""
    return {
        "parser": "telegram",
        "fetched_at": datetime.now(UTC).isoformat(),
        "posts": [p.to_json() for p in group],
        "target": asdict(target),
        "is_group_chat": is_group_chat,
        "is_private": is_private,
    }


def from_inputs(inputs: TelegramInputs) -> NormalizedVacancy[TelegramInputs] | None:
    """The vacancy from its input data (spec 028 §3.5); None if the post has no text."""
    item = posts_to_vacancy(
        [TgPost.from_json(p) for p in inputs["posts"]],
        TelegramTarget(**inputs["target"]),
        is_group_chat=inputs["is_group_chat"],
        is_private=inputs["is_private"],
    )
    if item is not None:
        item.inputs = inputs
    return item


def to_vacancy(
    group: list[TgPost], target: TelegramTarget, *, is_group_chat: bool, is_private: bool
) -> NormalizedVacancy[TelegramInputs] | None:
    """The vacancy of a post as collected: parsed from its input data."""
    return from_inputs(
        post_inputs(group, target, is_group_chat=is_group_chat, is_private=is_private)
    )


def in_target_topic(post: TgPost, target: TelegramTarget) -> bool:
    if target.topic_id is None:
        return True
    if target.topic_id == GENERAL_TOPIC_ID:
        # General has no topic header; messages of other topics carry forum_topic=True.
        return not post.forum_topic
    return post.forum_topic and post.topic_id == target.topic_id


class TelegramConnector(Connector):
    platform: ClassVar[str] = "telegram"

    def __init__(self) -> None:
        self._client: TelegramClient | None = None
        self.record_posts: list[TgPost] = []

    async def _connect(self, env: EnvSettings) -> TelegramClient:
        """The connected client of this connector: recheck opens many vacancies in a row, and
        one client must serve them all (a client per vacancy flooded the account, 2026-11-24)."""
        if self._client is not None and self._client.is_connected():
            return self._client
        path = session_path(env)
        if not path.exists():
            raise ConnectorError("Telegram не авторизован: выполните `va tg login`")
        client = make_client(env, path.read_text(encoding="utf-8").strip())
        try:
            await client.connect()
            if not await client.is_user_authorized():
                raise ConnectorError(
                    "Telegram-сессия недействительна: выполните `va tg login` заново"
                )
        except BaseException:
            with contextlib.suppress(Exception):
                await client.disconnect()  # don't leave a half-open client behind
            raise
        self._client = client
        return client

    async def _resolve(self, client: TelegramClient, target: TelegramTarget) -> Any:
        name = f"@{target.username}" if target.username else f"c/{target.chat_id}"
        try:
            if target.username:
                return await client.get_entity(target.username)
            try:
                return await client.get_entity(PeerChannel(target.chat_id))
            except ValueError:
                await client.get_dialogs()  # fill the entity cache for private chats
                return await client.get_entity(PeerChannel(target.chat_id))
        except (errors.UsernameNotOccupiedError, errors.UsernameInvalidError) as exc:
            raise ConnectorError(f"Telegram: чат {name} не найден") from exc
        except (errors.ChannelPrivateError, errors.ChannelInvalidError, ValueError) as exc:
            raise ConnectorError(
                f"Telegram: нет доступа к {name} — аккаунт не состоит в чате или чат приватный"
            ) from exc

    async def fetch(self, ctx: RunContext) -> AsyncIterator[NormalizedVacancy[TelegramInputs]]:
        source = source_as(ctx, TelegramSource)
        url = source.url
        try:
            target = parse_telegram_link(url)
        except InvalidTelegramLink as exc:
            raise ConnectorError(f"Telegram: {exc}") from exc
        client = await self._connect(ctx.env)
        entity = await self._resolve(client, target)

        is_forum = bool(getattr(entity, "forum", False))
        if target.topic_id is not None and not is_forum:
            raise ConnectorError(
                f"Telegram: {url} — чат не форум, а ссылка вида t.me/<chat>/<N> указывает на пост"
            )
        is_group_chat = bool(getattr(entity, "megagroup", False))
        is_private = isinstance(entity, User)  # a bot chat: only the bot's messages are vacancies

        last_id = int((ctx.cursor or {}).get("last_id", 0))
        kwargs: dict[str, Any] = {}
        if target.topic_id not in (None, GENERAL_TOPIC_ID):
            kwargs["reply_to"] = target.topic_id

        posts: list[TgPost] = []
        max_id, seen = last_id, 0
        try:
            async for msg in client.iter_messages(entity, **kwargs):
                if not isinstance(msg, Message):
                    continue
                if msg.date < ctx.since or seen >= ctx.max_items:
                    break  # older than max_age (every run, spec §6)
                if ctx.cursor is not None and msg.id <= last_id:
                    break  # only new posts: edits are found by rechecking (spec 036 §4.4)
                seen += 1
                max_id = max(max_id, msg.id)
                post = TgPost.from_message(msg)
                if is_private and post.outgoing:
                    continue
                if in_target_topic(post, target):
                    posts.append(post)
        except errors.FloodWaitError as exc:
            raise ConnectorError(f"Telegram: FloodWait, повторите через {exc.seconds} с") from exc
        except errors.MsgIdInvalidError as exc:
            raise ConnectorError(f"Telegram: топик {target.topic_id} не найден в {url}") from exc
        except errors.RPCError as exc:
            raise ConnectorError(f"Telegram: {exc.__class__.__name__}: {exc}") from exc

        # The history is read: release the session before the run opens follow links (a hung
        # page must not keep the Telegram client connected).
        await self.close()
        self.record_posts = posts
        if ctx.options.record_dir:
            _record(ctx.options.record_dir, ctx.source.id, posts)
        for group in group_albums(posts):
            vacancy = to_vacancy(group, target, is_group_chat=is_group_chat, is_private=is_private)
            if vacancy is not None:
                yield vacancy
        ctx.set_cursor({"last_id": max_id})

    async def fetch_one(
        self, ctx: RunContext, vacancy: StoredVacancy
    ) -> NormalizedVacancy[TelegramInputs] | None:
        """The same message again (its album too, if it has one)."""
        url = getattr(ctx.source, "url", "")
        try:
            target = parse_telegram_link(url)
        except InvalidTelegramLink as exc:
            raise ConnectorError(f"Telegram: {exc}") from exc
        client = await self._connect(ctx.env)
        entity = await self._resolve(client, target)
        try:
            msg = await client.get_messages(entity, ids=int(vacancy.external_id))
            if not isinstance(msg, Message):
                return None
            messages = [msg]
            if msg.grouped_id:  # an album: its messages have neighbouring ids
                around = range(msg.id - 9, msg.id + 10)
                found = await client.get_messages(entity, ids=list(around))
                messages = [m for m in found if isinstance(m, Message)
                            and m.grouped_id == msg.grouped_id]  # fmt: skip
        except errors.RPCError as exc:
            raise ConnectorError(f"Telegram: {exc.__class__.__name__}: {exc}") from exc
        posts = sorted((TgPost.from_message(m) for m in messages), key=lambda p: p.id)
        return to_vacancy(
            posts,
            target,
            is_group_chat=bool(getattr(entity, "megagroup", False)),
            is_private=isinstance(entity, User),
        )

    async def close(self) -> None:
        if self._client is not None:
            await self._client.disconnect()
            self._client = None


def _record(record_dir: Path, source_id: str, posts: list[TgPost]) -> None:
    record_dir.mkdir(parents=True, exist_ok=True)
    path = record_dir / f"{source_id}.json"
    path.write_text(
        json.dumps([p.to_json() for p in posts], ensure_ascii=False, indent=2), encoding="utf-8"
    )
