"""Chats, messages and branches of a vacancy (spec 045 §8). All database work of the chat."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from vacancy_aggregator.db.models import ChatMessage, ChatThread, Vacancy
from vacancy_aggregator.db.session import rowcount

DEFAULT_TITLE = "Новый чат"
TITLE_CHARS = 60
CLEAR_TEXT = "Контекст очищен"


class ChatNotFound(LookupError):
    pass


class MessageNotFound(LookupError):
    pass


@dataclass(frozen=True)
class ThreadRow:
    thread: ChatThread
    message_count: int
    last_message: str | None
    # The time the list is ordered by (issue #206): the newest message; null while the chat is
    # empty.
    last_message_at: datetime | None
    # The chat's own vacancy title; null for a general chat.
    vacancy_title: str | None


def _now() -> datetime:
    return datetime.now(UTC)


def _last_message_at() -> Any:
    """The newest message of the thread, as a correlated subquery (issue #206)."""
    return (
        select(func.max(ChatMessage.created_at))
        .where(ChatMessage.thread_id == ChatThread.id)
        .correlate(ChatThread)
        .scalar_subquery()
    )


async def _rows(session: AsyncSession, *conditions: Any) -> list[ThreadRow]:
    last_at = _last_message_at()
    result = await session.execute(
        select(ChatThread, Vacancy.effective_title, last_at.label("last_message_at"))
        .outerjoin(Vacancy, Vacancy.id == ChatThread.vacancy_id)
        .where(*conditions)
        # A chat rises on a new message; renaming or changing the resume does not move it (#206).
        # An empty chat keeps the place of its creation.
        .order_by(func.coalesce(last_at, ChatThread.created_at).desc(), ChatThread.id.desc())
    )
    out = []
    for thread, vacancy_title, last_message_at in result.all():
        count = await session.scalar(
            select(func.count()).select_from(ChatMessage).where(ChatMessage.thread_id == thread.id)
        )
        last = await session.scalar(
            select(ChatMessage.content)
            .where(ChatMessage.thread_id == thread.id)
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .limit(1)
        )
        out.append(ThreadRow(thread, count or 0, last, last_message_at, vacancy_title))
    return out


async def list_(session: AsyncSession, vacancy_id: int | None) -> list[ThreadRow]:
    """Chats of a vacancy; `None` — the general chats, those without a vacancy (spec 051 §3.1)."""
    return await _rows(
        session,
        ChatThread.vacancy_id.is_(None)
        if vacancy_id is None
        else ChatThread.vacancy_id == vacancy_id,
    )


async def list_all(session: AsyncSession) -> list[ThreadRow]:
    """Every chat of both screens, filtered on the client side by the request (issue #211)."""
    return await _rows(session)


async def create(
    session: AsyncSession,
    vacancy_id: int | None,
    *,
    cv_variant_id: int | None = None,
    provider_id: str | None = None,
    model: str | None = None,
    context_vacancy_id: int | None = None,
) -> ChatThread:
    row = ChatThread(
        vacancy_id=vacancy_id,
        title=DEFAULT_TITLE,
        cv_variant_id=cv_variant_id,
        provider_id=provider_id,
        model=model,
        context_vacancy_id=context_vacancy_id,
    )
    session.add(row)
    await session.flush()
    return row


async def get(session: AsyncSession, thread_id: int) -> ChatThread:
    row = await session.get(ChatThread, thread_id)
    if row is None:
        raise ChatNotFound(thread_id)
    return row


async def patch(
    session: AsyncSession,
    thread: ChatThread,
    *,
    fields: dict[str, Any],
) -> ChatThread:
    for field, value in fields.items():
        setattr(thread, field, value)
    thread.updated_at = _now()
    await session.flush()
    return thread


async def delete_(session: AsyncSession, thread_id: int) -> None:
    result = await session.execute(delete(ChatThread).where(ChatThread.id == thread_id))
    if not rowcount(result):
        raise ChatNotFound(thread_id)


async def touch(session: AsyncSession, thread: ChatThread) -> None:
    thread.updated_at = _now()
    await session.flush()


async def set_leaf(session: AsyncSession, thread: ChatThread, message_id: int) -> None:
    thread.current_leaf_id = message_id
    thread.updated_at = _now()
    await session.flush()


async def leaf(session: AsyncSession, thread: ChatThread) -> ChatMessage | None:
    """`current_leaf_id` when it is a message of this chat; otherwise the newest message."""
    if thread.current_leaf_id is not None:
        row = await session.get(ChatMessage, thread.current_leaf_id)
        if row is not None and row.thread_id == thread.id:
            return row
    return await session.scalar(
        select(ChatMessage)
        .where(ChatMessage.thread_id == thread.id)
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(1)
    )


async def path(session: AsyncSession, thread: ChatThread) -> list[ChatMessage]:
    """The active branch: from the leaf up by `parent_id`, then root first."""
    out: list[ChatMessage] = []
    seen: set[int] = set()
    row = await leaf(session, thread)
    while row is not None and row.id not in seen:
        out.append(row)
        seen.add(row.id)
        row = await session.get(ChatMessage, row.parent_id) if row.parent_id else None
    out.reverse()
    return out


async def path_to(session: AsyncSession, message: ChatMessage) -> list[ChatMessage]:
    """The branch that ends at `message` — for the history of a repeat or an edit."""
    out: list[ChatMessage] = []
    seen: set[int] = set()
    row: ChatMessage | None = message
    while row is not None and row.id not in seen:
        out.append(row)
        seen.add(row.id)
        row = await session.get(ChatMessage, row.parent_id) if row.parent_id else None
    out.reverse()
    return out


async def siblings(session: AsyncSession, message: ChatMessage) -> list[int]:
    """Every message with the same parent, oldest first — the versions of one turn."""
    condition = (
        ChatMessage.parent_id == message.parent_id
        if message.parent_id is not None
        else ChatMessage.parent_id.is_(None)
    )
    rows = await session.scalars(
        select(ChatMessage.id)
        .where(ChatMessage.thread_id == message.thread_id, condition)
        .order_by(ChatMessage.created_at, ChatMessage.id)
    )
    return list(rows)


async def append(
    session: AsyncSession,
    thread: ChatThread,
    *,
    parent_id: int | None,
    role: str,
    kind: str,
    content: str = "",
    status: str = "done",
    command_id: str | None = None,
    preset_id: str | None = None,
    provider_id: str | None = None,
    model: str | None = None,
    params: dict[str, Any] | None = None,
    system_prompt: str = "",
    context: dict[str, Any] | None = None,
    artifact: dict[str, Any] | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    duration_ms: int | None = None,
) -> ChatMessage:
    row = ChatMessage(
        thread_id=thread.id,
        parent_id=parent_id,
        role=role,
        kind=kind,
        content=content,
        status=status,
        command_id=command_id,
        preset_id=preset_id,
        provider_id=provider_id,
        model=model,
        params=params or {},
        system_prompt=system_prompt,
        context=context or {},
        artifact=artifact,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        duration_ms=duration_ms,
    )
    session.add(row)
    await session.flush()
    if role == "user" and thread.title == DEFAULT_TITLE:
        title = " ".join(content.split())[:TITLE_CHARS]
        if title:
            thread.title = title
    await set_leaf(session, thread, row.id)
    return row


async def get_message(session: AsyncSession, thread_id: int, message_id: int) -> ChatMessage:
    row = await session.get(ChatMessage, message_id)
    if row is None or row.thread_id != thread_id:
        raise MessageNotFound(message_id)
    return row


async def clear(session: AsyncSession, thread: ChatThread) -> ChatMessage:
    """A context boundary note; two in a row are one (spec §3.5)."""
    current = await leaf(session, thread)
    if current is not None and current.kind == "clear":
        return current
    return await append(
        session,
        thread,
        parent_id=current.id if current else None,
        role="note",
        kind="clear",
        content=CLEAR_TEXT,
    )


async def note(
    session: AsyncSession, thread: ChatThread, content: str, *, kind: str
) -> ChatMessage:
    current = await leaf(session, thread)
    return await append(
        session,
        thread,
        parent_id=current.id if current else None,
        role="note",
        kind=kind,
        content=content,
    )


async def _subtree_leaves(session: AsyncSession, message: ChatMessage) -> list[ChatMessage]:
    leaves: list[ChatMessage] = []
    stack = [message]
    while stack:
        node = stack.pop()
        children = list(
            await session.scalars(select(ChatMessage).where(ChatMessage.parent_id == node.id))
        )
        if not children:
            leaves.append(node)
        else:
            stack.extend(children)
    return leaves


async def activate(session: AsyncSession, thread: ChatThread, message_id: int) -> ChatMessage:
    """The latest leaf of the chosen version's subtree becomes the active one (spec §8.3)."""
    message = await get_message(session, thread.id, message_id)
    leaves = await _subtree_leaves(session, message)
    chosen = max(leaves, key=lambda m: (m.created_at, m.id))
    await set_leaf(session, thread, chosen.id)
    return chosen


async def stop_stale(session: AsyncSession) -> int:
    """`running` messages left by a process that died mid-stream."""
    result = await session.execute(
        update(ChatMessage)
        .where(ChatMessage.status == "running")
        .values(status="stopped", error="генерация прервана")
    )
    return rowcount(result)


def message_dict(row: ChatMessage, siblings: list[int], *, detail: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": row.id,
        "parent_id": row.parent_id,
        "role": row.role,
        "kind": row.kind,
        "content": row.content,
        "command_id": row.command_id,
        "status": row.status,
        "error": row.error,
        "preset_id": row.preset_id,
        "provider_id": row.provider_id,
        "model": row.model,
        "input_tokens": row.input_tokens,
        "output_tokens": row.output_tokens,
        "duration_ms": row.duration_ms,
        "created_at": row.created_at,
        "artifact": row.artifact,
        "siblings": siblings,
        "sibling_index": siblings.index(row.id) if row.id in siblings else 0,
        "sibling_count": len(siblings),
    }
    if detail:
        data |= {
            "params": row.params or {},
            "system_prompt": row.system_prompt,
            "context": row.context or {},
        }
    return data


async def message_payload(session: AsyncSession, row: ChatMessage) -> dict[str, Any]:
    return message_dict(row, await siblings(session, row))


async def message_detail(session: AsyncSession, row: ChatMessage) -> dict[str, Any]:
    return message_dict(row, await siblings(session, row), detail=True)


def thread_dict(row: ThreadRow) -> dict[str, Any]:
    t = row.thread
    return {
        "id": t.id,
        "vacancy_id": t.vacancy_id,
        "context_vacancy_id": t.context_vacancy_id,
        "title": t.title,
        "vacancy_title": row.vacancy_title,
        "cv_variant_id": t.cv_variant_id,
        "provider_id": t.provider_id,
        "model": t.model,
        "preset_id": t.preset_id,
        "created_at": t.created_at,
        "updated_at": t.updated_at,
        "message_count": row.message_count,
        "last_message": row.last_message,
        "last_message_at": row.last_message_at,
    }


async def detail(
    session: AsyncSession,
    thread: ChatThread,
    vacancy_title: str | None,
    context_vacancy_title: str | None = None,
) -> dict[str, Any]:
    """The thread with the active branch; each message carries its versions."""
    branch = await path(session, thread)
    messages = [await message_payload(session, row) for row in branch]
    count = await session.scalar(
        select(func.count()).select_from(ChatMessage).where(ChatMessage.thread_id == thread.id)
    )
    last = await session.scalar(
        select(ChatMessage.content)
        .where(ChatMessage.thread_id == thread.id)
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(1)
    )
    last_at = await session.scalar(
        select(func.max(ChatMessage.created_at)).where(ChatMessage.thread_id == thread.id)
    )
    base = thread_dict(ThreadRow(thread, count or 0, last, last_at, vacancy_title))
    return {
        **base,
        "context_vacancy_title": context_vacancy_title,
        "messages": messages,
    }
