"""Parsing Telegram source links (spec §3.3)."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class TelegramTarget:
    username: str | None = None  # public chat
    chat_id: int | None = None  # private chat: internal id without the -100 prefix
    topic_id: int | None = None

    def post_url(self, message_id: int) -> str:
        if self.username:
            return f"https://t.me/{self.username}/{message_id}"
        return f"https://t.me/c/{self.chat_id}/{message_id}"


class InvalidTelegramLink(ValueError):
    pass


_RE = re.compile(
    r"^(?:https?://)?(?:t|telegram)\.me/"
    r"(?:(?P<s>s)/)?(?:(?P<c>c)/)?(?P<chat>[A-Za-z0-9_]+)(?:/(?P<topic>\d+))?/?(?:\?.*)?$"
)
_AT_RE = re.compile(r"^@(?P<chat>[A-Za-z0-9_]+)(?:/(?P<topic>\d+))?$")


def parse_telegram_link(url: str) -> TelegramTarget:
    """Parse a Telegram source.

    Accepts @user, @user/<topic>, t.me/<user>[/<topic>], t.me/c/<id>/<topic>, t.me/c/<user>/<topic>.
    """
    url = url.strip()
    if re.search(r"t\.me/(?:\+|joinchat/)", url):
        raise InvalidTelegramLink(f"{url}: invite links are not supported, use the chat link")
    m = _AT_RE.match(url) or _RE.match(url)
    if not m:
        raise InvalidTelegramLink(f"{url}: expected @channel or a t.me chat link")
    chat, topic = m["chat"], int(m["topic"]) if m["topic"] else None
    if m.re is _RE and m["c"] and chat.isdigit():
        return TelegramTarget(chat_id=int(chat), topic_id=topic)
    if chat.isdigit() or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", chat):
        raise InvalidTelegramLink(f"{url}: invalid chat username {chat!r}")
    # t.me/c/<username>/<topic> is non-standard but used in the spec: treat as a public chat.
    return TelegramTarget(username=chat, topic_id=topic)


_POST_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?(?:t|telegram)\.me/(?:s/)?"
    r"(?:c/(?P<chat_id>\d+)|(?P<chat>[A-Za-z][A-Za-z0-9_]{3,31}))"
    r"(?:/(?P<topic>\d+))?/(?P<post>\d+)/?(?:[?#].*)?$"
)


@dataclass(frozen=True)
class TelegramPost:
    """A link to one post (spec 023 §2): `t.me/<chat>[/<topic>]/<id>`, also `t.me/c/<id>/…`."""

    chat: TelegramTarget  # without a topic: a post id is unique within the chat
    message_id: int

    @property
    def key(self) -> str:
        """`telegram:<username>/<id>` or `telegram:c/<chat id>/<id>` (spec 023 §3)."""
        chat = self.chat.username.lower() if self.chat.username else f"c/{self.chat.chat_id}"
        return f"telegram:{chat}/{self.message_id}"

    @property
    def url(self) -> str:
        return self.chat.post_url(self.message_id)

    @property
    def chat_url(self) -> str:
        if self.chat.username:
            return f"https://t.me/{self.chat.username}"
        return f"https://t.me/c/{self.chat.chat_id}"


def parse_post_link(url: str) -> TelegramPost | None:
    """The post a link points to; None if it is not a post link (a chat, an invite, a site)."""
    m = _POST_RE.match(url.strip())
    if not m:
        return None
    if m["chat_id"]:
        return TelegramPost(TelegramTarget(chat_id=int(m["chat_id"])), int(m["post"]))
    return TelegramPost(TelegramTarget(username=m["chat"]), int(m["post"]))
