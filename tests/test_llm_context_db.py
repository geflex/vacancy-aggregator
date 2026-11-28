"""Memory and the extra profile over the API (spec 053 §6): one row, version, 409, limits."""

from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.domain import llm_context as lc

pytestmark = pytest.mark.db


@pytest.fixture
async def client(db: async_sessionmaker[AsyncSession]) -> AsyncIterator[httpx.AsyncClient]:
    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import get_session

    async def session():
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_document_is_created_on_first_read(client: httpx.AsyncClient) -> None:
    first = (await client.get("/api/llm-context")).json()
    assert first["memory"] == "" and first["memory_enabled"] is True
    assert first["profile_extra"] == ""
    assert first["usage"] == {
        "chats": True,
        "cover_letter": True,
        "tailor": True,
        "interview": True,
    }
    assert first["version"] == 1
    assert first["limits"] == {
        "memory_chars": lc.MEMORY_CHARS,
        "profile_extra_chars": lc.PROFILE_EXTRA_CHARS,
    }
    again = (await client.get("/api/llm-context")).json()
    assert again["version"] == 1


async def test_save_bumps_the_version_and_a_stale_one_is_409(client: httpx.AsyncClient) -> None:
    doc = (await client.get("/api/llm-context")).json()
    body = {
        "memory": " не предлагать геймдев ",
        "memory_enabled": True,
        "profile_extra": "Пет-проект: телеграм-бот",
        "usage": {"chats": True, "cover_letter": False, "tailor": True, "interview": False},
        "version": doc["version"],
    }
    r = await client.put("/api/llm-context", json=body)
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["memory"] == "не предлагать геймдев" and saved["version"] == doc["version"] + 1
    assert saved["usage"]["cover_letter"] is False

    stale = await client.put("/api/llm-context", json={**body, "memory": "другое"})
    assert stale.status_code == 409
    detail = stale.json()["detail"]
    assert detail["stale"] is True and detail["code"] == "stale"
    assert "изменилась" in detail["message"]

    # Clearing the text removes it from the next read; the version grows again.
    cleared = await client.put(
        "/api/llm-context",
        json={**body, "memory": "", "profile_extra": "", "version": saved["version"]},
    )
    assert cleared.status_code == 200, cleared.text
    now = (await client.get("/api/llm-context")).json()
    assert now["memory"] == "" and now["profile_extra"] == ""
    assert now["version"] == saved["version"] + 1


async def test_invalid_usage_and_too_long_text_are_422(client: httpx.AsyncClient) -> None:
    doc = (await client.get("/api/llm-context")).json()
    base = {
        "memory": "",
        "memory_enabled": True,
        "profile_extra": "",
        "usage": doc["usage"],
        "version": doc["version"],
    }
    r = await client.put("/api/llm-context", json={**base, "usage": {**doc["usage"], "nope": True}})
    assert r.status_code == 422
    r = await client.put("/api/llm-context", json={**base, "memory": "x" * (lc.DOCUMENT_MAX + 1)})
    assert r.status_code == 422
    r = await client.put("/api/llm-context", json={**base, "memory_enabled": "да"})
    assert r.status_code == 422


async def test_domain_reads_and_writes_one_row(
    db: async_sessionmaker[AsyncSession],
) -> None:
    async with db.begin() as session:
        context = await lc.get(session)
        assert context.version == 1
        saved = await lc.update(
            session,
            memory=" память ",
            memory_enabled=True,
            profile_extra="факты",
            usage=lc.Usage(tailor=False),
            version=context.version,
        )
        assert saved.memory == "память" and saved.version == 2
        with pytest.raises(lc.LlmContextStale):
            await lc.update(
                session,
                memory="x",
                memory_enabled=True,
                profile_extra="",
                usage=lc.Usage(),
                version=1,
            )
        with pytest.raises(lc.LlmContextInvalid):
            await lc.update(
                session,
                memory="x" * (lc.DOCUMENT_MAX + 1),
                memory_enabled=True,
                profile_extra="",
                usage=lc.Usage(),
                version=2,
            )
    async with db.begin() as session:
        assert (await lc.get(session)).memory == "память"


async def test_schema_holds_one_row_and_the_new_message_kinds(
    db: async_sessionmaker[AsyncSession],
) -> None:
    with pytest.raises(IntegrityError):
        async with db.begin() as session:
            await session.execute(text("INSERT INTO user_llm_context (id) VALUES (2)"))
    async with db.begin() as session:
        await session.execute(text("INSERT INTO user_llm_context (id) VALUES (1)"))
        row = (
            await session.execute(text("SELECT usage, version FROM user_llm_context WHERE id = 1"))
        ).one()
        assert row.usage == lc.DEFAULT_USAGE and row.version == 1
        thread_id = (
            await session.execute(text("INSERT INTO chat_threads DEFAULT VALUES RETURNING id"))
        ).scalar_one()
        for kind in ("memory", "profile_extra"):
            await session.execute(
                text("INSERT INTO chat_messages (thread_id, role, kind) VALUES (:t, 'note', :k)"),
                {"t": thread_id, "k": kind},
            )
    with pytest.raises(IntegrityError):
        async with db.begin() as session:
            await session.execute(
                text(
                    "INSERT INTO chat_messages (thread_id, role, kind) VALUES (:t, 'note', 'nope')"
                ),
                {"t": thread_id},
            )
