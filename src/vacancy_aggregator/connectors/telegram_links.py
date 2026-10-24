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
