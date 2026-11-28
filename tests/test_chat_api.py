"""The chat and the letter draft over the API (specs 045, 046), provider mocked."""

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from test_cv_db import PROFILE, SKILLS

from vacancy_aggregator.chat.store import ChatConfigStore
from vacancy_aggregator.db.models import Source, Vacancy, VacancyGroup
from vacancy_aggregator.domain import position_sync
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.llm.store import LlmStore
from vacancy_aggregator.tailor import service as tailor_service
from vacancy_aggregator.tailor.schema import TailorReply

pytestmark = pytest.mark.db


LLM = """
providers:
  - id: anthropic
    protocol: anthropic
presets:
  - id: a
    provider: anthropic
    model: claude-test
    params: {max_tokens: 300}
default_preset: a
tailor_presets:
  - id: t
    provider: anthropic
    model: claude-test
default_tailor_preset: t
"""

CHAT = """
commands:
  - id: cv-eval
    name: Оценить
    kind: prompt
    prompt: p1
    context: [vacancy]
    history: false
  - id: with-extra
    name: С фактами
    kind: prompt
    prompt: p1
    context: [profile-extra]
    history: false
  - id: cl-eval
    name: Письмо
    kind: prompt
    prompt: p2
    context: [vacancy, draft]
    history: false
  - id: cv-tailor
    kind: tailor
  - id: cl-write
    kind: cover_letter
  - id: interview-prepare
    kind: interview
limits:
  history_chars: 1000
  vacancy_chars: 500
  resume_chars: 500
  draft_chars: 500
"""


def _sse(*payloads: dict | str) -> bytes:
    return b"".join(
        f"data: {p if isinstance(p, str) else json.dumps(p)}\n\n".encode() for p in payloads
    )


class Provider:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def body(self, i: int = -1) -> dict:
        return json.loads(self.requests[i].content)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        content = _sse(
            {"type": "message_start", "message": {"usage": {"input_tokens": 10}}},
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Ответ"}},
            {"type": "message_delta", "usage": {"output_tokens": 2}},
            {"type": "message_stop"},
        )
        return httpx.Response(200, content=content, headers={"content-type": "text/event-stream"})


@pytest.fixture
async def client(db, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import vacancy_aggregator.prompts.store as prompt_store_module
    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import (
        get_chat_store,
        get_llm_http,
        get_llm_store,
        get_prompt_store,
        get_resumes,
        get_session,
        get_session_factory,
        get_skill_store,
    )
    from vacancy_aggregator.domain.applications import ResumeStore
    from vacancy_aggregator.llm.secrets import get_secret_store
    from vacancy_aggregator.prompts.store import PromptStore
    from vacancy_aggregator.skills import SkillStore

    (tmp_path / "skills.yaml").write_text(SKILLS, encoding="utf-8")
    skills = SkillStore(tmp_path / "skills.yaml")
    (tmp_path / "llm.yaml").write_text(LLM, encoding="utf-8")
    llm = LlmStore(tmp_path / "llm.yaml")
    (tmp_path / "chat.yaml").write_text(CHAT, encoding="utf-8")
    chat = ChatConfigStore(tmp_path / "chat.yaml")
    prompts = PromptStore(tmp_path / "prompts.yaml")
    prompts.save(
        {
            "prompts": [
                {"id": "p1", "name": "Оценка", "text": "Оцени это."},
                {"id": "p2", "name": "Письмо", "text": "Оцени письмо."},
            ]
        }
    )
    monkeypatch.setattr(prompt_store_module, "get_prompt_store", lambda: prompts)
    secrets = SecretStore(tmp_path / "data" / "secrets.yaml")
    secrets.set("anthropic", "sk-test")
    provider = Provider()
    http = httpx.AsyncClient(transport=httpx.MockTransport(provider))

    async def session():
        async with db.begin() as s:
            yield s

    app = create_app(frontend_dist=None, sync_on_start=False)
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_session_factory] = lambda: db
    app.dependency_overrides[get_skill_store] = lambda: skills
    app.dependency_overrides[get_resumes] = lambda: ResumeStore(tmp_path)
    app.dependency_overrides[get_llm_store] = lambda: llm
    app.dependency_overrides[get_chat_store] = lambda: chat
    app.dependency_overrides[get_prompt_store] = lambda: prompts
    app.dependency_overrides[get_secret_store] = lambda: secrets
    app.dependency_overrides[get_llm_http] = lambda: http

    async with db.begin() as s:
        s.add(Source(id="hh", platform="hh", name="hh.ru"))
        await s.flush()
        group = VacancyGroup()
        s.add(group)
        await s.flush()
        vacancy = Vacancy(
            source_id="hh",
            external_id="1",
            title="Python-разработчик",
            description_text="FastAPI и PostgreSQL",
            group_id=group.id,
            source_metadata={"company": "Acme", "skills": [{"name": "FastAPI"}]},
        )
        s.add(vacancy)
        await s.flush()
        position_sync.touch(s, vacancy)
        await position_sync.apply(s)
        vacancy_id = vacancy.id

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.provider = provider  # type: ignore[attr-defined]
        c.chat = chat  # type: ignore[attr-defined]
        c.vacancy_id = vacancy_id  # type: ignore[attr-defined]
        yield c
    await http.aclose()


def _lines(r: httpx.Response) -> list[dict]:
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in r.text.splitlines() if line]


async def _chat(client) -> int:
    r = await client.post(f"/api/vacancies/{client.vacancy_id}/chats", json={})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _send(client, chat_id: int, content: str) -> list[dict]:
    r = await client.post(f"/api/chats/{chat_id}/messages", json={"content": content})
    return _lines(r)


async def test_free_message_and_history(client) -> None:
    chat_id = await _chat(client)
    events = await _send(client, chat_id, "Что улучшить?")
    assert events[0]["user_message"]["content"] == "Что улучшить?"
    assert {"delta": "Ответ"} in events
    assert events[-1]["done"] is True
    assert events[-1]["message"]["content"] == "Ответ"
    assert events[-1]["message"]["kind"] == "text"
    body = client.provider.body()
    assert body["messages"][0]["content"][0]["text"] == "Что улучшить?"
    assert "FastAPI" in body["system"] and "Acme" in body["system"]
    assert "keys" not in body

    await _send(client, chat_id, "И ещё")
    body = client.provider.body()
    # The branch: question, answer, next question.
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]

    detail = (await client.get(f"/api/chats/{chat_id}")).json()
    assert detail["vacancy_title"] == "Python-разработчик"
    assert len(detail["messages"]) == 4
    assert detail["messages"][0]["sibling_count"] == 1


async def test_regenerate_creates_a_version(client) -> None:
    chat_id = await _chat(client)
    events = await _send(client, chat_id, "Привет")
    answer_id = events[-1]["message"]["id"]
    r = await client.post(f"/api/chats/{chat_id}/regenerate", json={"message_id": answer_id})
    again = _lines(r)
    assert again[-1]["message"]["id"] != answer_id
    detail = (await client.get(f"/api/chats/{chat_id}")).json()
    user = detail["messages"][0]
    assert user["sibling_count"] == 1
    answer = detail["messages"][-1]
    assert answer["sibling_count"] == 2 and answer["sibling_index"] == 1
    # Back to the first version.
    r = await client.post(f"/api/chats/{chat_id}/activate", json={"message_id": answer_id})
    assert r.status_code == 200, r.text
    assert r.json()["messages"][-1]["id"] == answer_id


async def test_clear_help_and_unknown_command(client) -> None:
    chat_id = await _chat(client)
    await _send(client, chat_id, "Первый вопрос")
    events = await _send(client, chat_id, "/clear")
    assert events[-1]["message"]["kind"] == "clear"
    await _send(client, chat_id, "После очистки")
    body = client.provider.body()
    assert len(body["messages"]) == 1  # the segment after /clear only

    events = await _send(client, chat_id, "/help")
    assert events[-1]["message"]["kind"] == "help"
    assert "/clear" in events[-1]["message"]["content"]

    r = await client.post(f"/api/chats/{chat_id}/messages", json={"content": "/nope"})
    assert r.status_code == 422
    r = await client.post(f"/api/chats/{chat_id}/messages", json={"content": "   "})
    assert r.status_code == 422


async def test_prompt_command_skips_history(client) -> None:
    chat_id = await _chat(client)
    await _send(client, chat_id, "Старое сообщение")
    events = await _send(client, chat_id, "/cv-eval сделай кратко")
    assert events[0]["user_message"]["command_id"] == "cv-eval"
    assert events[0]["user_message"]["content"] == "сделай кратко"
    body = client.provider.body()
    # history: false — only the current message; the command's prompt is in the system part.
    assert len(body["messages"]) == 1
    assert body["messages"][0]["content"][0]["text"] == "сделай кратко"
    assert "Оцени это." in body["system"]


async def test_config_round_trip_and_errors(client) -> None:
    cfg = (await client.get("/api/chat/config")).json()
    assert [c["id"] for c in cfg["commands"]] == [
        "cv-eval",
        "with-extra",
        "cl-eval",
        "cv-tailor",
        "cl-write",
        "interview-prepare",
    ]
    assert cfg["default_prompt"] and "инструментов" in cfg["default_prompt"]

    body = {
        "version": cfg["version"],
        "commands": cfg["commands"]
        + [{"id": "c2", "name": "Своя", "kind": "prompt", "prompt": "p1", "context": ["draft"]}],
        "limits": cfg["limits"],
    }
    r = await client.put("/api/chat/config", json=body)
    assert r.status_code == 200, r.text
    assert [c["id"] for c in r.json()["commands"]] == [
        "cv-eval",
        "with-extra",
        "cl-eval",
        "cv-tailor",
        "cl-write",
        "interview-prepare",
        "c2",
    ]

    bad = {
        "version": r.json()["version"],
        "commands": [{"id": "c3", "kind": "prompt", "prompt": "missing"}],
        "limits": cfg["limits"],
    }
    r = await client.put("/api/chat/config", json=bad)
    assert r.status_code == 422, r.text
    assert "нет промпта" in str(r.json())


async def test_draft_from_chat_and_api(client) -> None:
    chat_id = await _chat(client)
    events = await _send(client, chat_id, "Напиши письмо")
    message_id = events[-1]["message"]["id"]
    r = await client.post(f"/api/chats/{chat_id}/messages/{message_id}/save-draft")
    assert r.status_code == 200, r.text
    draft = r.json()["draft"]
    assert draft["text"] == "Ответ" and draft["source"] == "chat"
    assert r.json()["message"]["artifact"]["draft"] is True

    r = await client.get(f"/api/vacancies/{client.vacancy_id}/cover-letter-draft")
    assert r.json()["text"] == "Ответ"

    r = await client.put(
        f"/api/vacancies/{client.vacancy_id}/cover-letter-draft",
        json={"text": "Ручной текст", "source": "manual"},
    )
    assert r.json()["text"] == "Ручной текст"
    r = await client.delete(f"/api/vacancies/{client.vacancy_id}/cover-letter-draft")
    assert r.status_code == 204
    assert (
        await client.get(f"/api/vacancies/{client.vacancy_id}/cover-letter-draft")
    ).json() is None


async def test_delete_chat(client) -> None:
    chat_id = await _chat(client)
    await _send(client, chat_id, "Привет")
    assert (await client.delete(f"/api/chats/{chat_id}")).status_code == 204
    assert (await client.get(f"/api/chats/{chat_id}")).status_code == 404


async def _variant(client) -> int:
    r = await client.put("/api/cv/profile", json={"document": PROFILE, "version": 1})
    assert r.status_code == 200, r.text
    r = await client.post(
        "/api/cv/variants",
        json={"name": "Chat", "vacancy_id": client.vacancy_id, "overrides": {"lang": "ru"}},
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


async def test_feature_commands_need_a_resume(client) -> None:
    chat_id = await _chat(client)
    for command in ("/cl-write", "/cv-tailor"):
        r = await client.post(f"/api/chats/{chat_id}/messages", json={"content": command})
        assert r.status_code == 409, r.text
    assert client.provider.requests == []


class _TailorWriter:
    async def ainvoke(self, messages):
        return {
            "raw": SimpleNamespace(usage_metadata={}),
            "parsed": TailorReply(suggestions=[]),
            "parsing_error": None,
        }


async def test_cv_tailor_makes_a_variant_of_the_selected_resume(client, monkeypatch) -> None:
    """045 §7.1: a resume not bound to the vacancy gets a child under it, and the chat switches."""
    monkeypatch.setattr(tailor_service, "writer_for", lambda prepared: _TailorWriter())
    bound = await _variant(client)
    chat_id = await _chat(client)
    await client.patch(f"/api/chats/{chat_id}", json={"cv_variant_id": bound})
    events = await _send(client, chat_id, "/cv-tailor")
    assert events[-1]["message"]["artifact"]["variant_id"] == bound

    base = (
        await client.post("/api/cv/variants", json={"name": "Base", "overrides": {"lang": "ru"}})
    ).json()
    before = len((await client.get("/api/cv/variants")).json())
    await client.patch(f"/api/chats/{chat_id}", json={"cv_variant_id": base["id"]})
    events = await _send(client, chat_id, "/cv-tailor сделай акцент на бэкенде")
    assert events[-1]["message"]["status"] == "done"

    variant_id = events[-1]["message"]["artifact"]["variant_id"]
    assert variant_id != base["id"]
    created = (await client.get(f"/api/cv/variants/{variant_id}")).json()
    assert created["parent_id"] == base["id"]
    assert created["vacancy"]["id"] == client.vacancy_id
    assert created["name"] == "Acme — Python-разработчик"
    detail = (await client.get(f"/api/chats/{chat_id}")).json()
    assert detail["cv_variant_id"] == variant_id  # the chat is on the created variant now
    assert len((await client.get("/api/cv/variants")).json()) == before + 1


async def test_interview_prepare_is_a_card(client) -> None:
    chat_id = await _chat(client)
    events = await _send(client, chat_id, "/interview-prepare упор на архитектуру")
    message = events[-1]["message"]
    assert message["kind"] == "interview"
    assert message["artifact"]["vacancy_id"] == client.vacancy_id
    assert "архитектуру" in message["artifact"]["wishes"]
    assert client.provider.requests == []  # the card itself calls no model


async def test_cover_letter_writes_the_draft(client) -> None:
    variant_id = await _variant(client)
    chat_id = await _chat(client)
    r = await client.patch(f"/api/chats/{chat_id}", json={"cv_variant_id": variant_id})
    assert r.status_code == 200, r.text
    events = await _send(client, chat_id, "/cl-write сделай короче")
    message = events[-1]["message"]
    assert message["kind"] == "cover_letter"
    assert message["content"] == "Ответ"
    assert message["artifact"]["draft_updated"] is True

    draft = (await client.get(f"/api/vacancies/{client.vacancy_id}/cover-letter-draft")).json()
    assert draft["text"] == "Ответ" and draft["source"] == "generation"
    generation = (await client.get("/api/llm/generations?limit=1")).json()["items"][0]
    assert generation["vacancy_id"] == client.vacancy_id and generation["output"] == "Ответ"

    # A non-empty draft is not overwritten by the next /cl-write: only by its button.
    await _send(client, chat_id, "/cl-write")
    draft = (await client.get(f"/api/vacancies/{client.vacancy_id}/cover-letter-draft")).json()
    assert draft["text"] == "Ответ"

    # /cl-eval evaluates that draft, not the last answer.
    events = await _send(client, chat_id, "/cl-eval")
    assert events[-1]["message"]["kind"] == "text"
    body = client.provider.body()
    assert "## Черновик сопроводительного письма" in body["system"]
    assert "Ответ" in body["system"]


async def test_cover_letter_prompt_carries_memory_and_extra(client) -> None:
    await _set_context(
        client, memory="письма всегда на английском", profile_extra="Пет-проект: бот"
    )
    variant_id = await _variant(client)
    chat_id = await _chat(client)
    await client.patch(f"/api/chats/{chat_id}", json={"cv_variant_id": variant_id})
    events = await _send(client, chat_id, "/cl-write")
    message = events[-1]["message"]
    generation = (await client.get("/api/llm/generations?limit=1")).json()["items"][0]
    detail = (await client.get(f"/api/llm/generations/{generation['id']}")).json()
    prompt = detail["user_prompt"]
    order = [
        prompt.index("## Резюме"),
        prompt.index("## Вакансия"),
        prompt.index("## Дополнительные сведения профиля"),
        prompt.index("## Язык письма"),
        prompt.index("## Память пользователя"),
    ]
    assert order == sorted(order)
    assert "Пет-проект: бот" in prompt and "письма всегда на английском" in prompt
    shown = (await client.get(f"/api/chats/{chat_id}/messages/{message['id']}")).json()["context"]
    assert shown["memory"]["included"] is True
    assert shown["profile_extra"]["included"] is True


# --- general chats (spec 051) --------------------------------------------------------------------


async def _general(client, **body) -> int:
    r = await client.post("/api/chats", json=body)
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["vacancy_id"] is None
    return data["id"]


async def test_chat_list_filter_and_last_message(client) -> None:
    """The list of both screens (#206, #211): all, general or one vacancy, by the last message."""
    vacancy_chat = await _chat(client)
    general = await _general(client)

    all_chats = (await client.get("/api/chats")).json()
    assert {c["id"] for c in all_chats} == {vacancy_chat, general}
    assert [c["id"] for c in (await client.get("/api/chats?vacancy=none")).json()] == [general]
    assert [
        c["id"] for c in (await client.get(f"/api/chats?vacancy={client.vacancy_id}")).json()
    ] == [vacancy_chat]
    assert (await client.get("/api/chats?vacancy=nope")).status_code == 422
    row = next(c for c in all_chats if c["id"] == vacancy_chat)
    assert row["vacancy_title"] == "Python-разработчик"
    assert row["last_message_at"] is None and row["last_message"] is None

    # Renaming changes neither the order nor the visible time of an empty chat.
    order = [c["id"] for c in all_chats]
    r = await client.patch(f"/api/chats/{vacancy_chat}", json={"title": "Переименован"})
    assert r.status_code == 200, r.text
    renamed = (await client.get("/api/chats")).json()
    assert [c["id"] for c in renamed] == order
    assert next(c for c in renamed if c["id"] == vacancy_chat)["last_message_at"] is None

    # A new message raises the chat and becomes its visible time.
    await _send(client, vacancy_chat, "Вопрос")
    rows = (await client.get("/api/chats")).json()
    assert rows[0]["id"] == vacancy_chat
    assert rows[0]["last_message"] == "Ответ"
    assert rows[0]["last_message_at"] is not None
    listed = (await client.get(f"/api/vacancies/{client.vacancy_id}/chats")).json()
    assert listed[0]["last_message_at"] == rows[0]["last_message_at"]


async def test_general_chat_uses_the_profile_and_no_vacancy(client) -> None:
    r = await client.put("/api/cv/profile", json={"document": PROFILE, "version": 1})
    assert r.status_code == 200, r.text
    chat_id = await _general(client)
    detail = (await client.get(f"/api/chats/{chat_id}")).json()
    assert detail["context_vacancy_id"] is None
    assert detail["vacancy_title"] is None and detail["context_vacancy_title"] is None
    assert [c["id"] for c in (await client.get("/api/chats?vacancy=none")).json()] == [chat_id]
    assert (await client.get(f"/api/vacancies/{client.vacancy_id}/chats")).json() == []

    events = await _send(client, chat_id, "Что у меня с опытом?")
    assert events[-1]["done"] is True
    system = client.provider.body()["system"]
    assert "Иван Петров" in system  # the profile is the general chat's resume layer
    assert "## Вакансия" not in system  # no vacancy by default

    # The context vacancy is optional: once chosen, both the block and the title are there.
    r = await client.patch(f"/api/chats/{chat_id}", json={"context_vacancy_id": client.vacancy_id})
    assert r.status_code == 200, r.text
    assert r.json()["context_vacancy_id"] == client.vacancy_id
    detail = (await client.get(f"/api/chats/{chat_id}")).json()
    assert detail["context_vacancy_title"] == "Python-разработчик"
    await _send(client, chat_id, "Сравни с вакансией")
    system = client.provider.body()["system"]
    assert "## Вакансия" in system and "Acme" in system


async def test_general_chat_commands_need_a_vacancy(client) -> None:
    chat_id = await _general(client)
    for command in ("/cv-tailor", "/cl-write", "/interview-prepare", "/cv-eval"):
        r = await client.post(f"/api/chats/{chat_id}/messages", json={"content": command})
        assert r.status_code == 409, (command, r.text)
    assert client.provider.requests == []

    # /cl-eval is a prompt command: with a context vacancy it reads that vacancy's draft.
    await client.patch(f"/api/chats/{chat_id}", json={"context_vacancy_id": client.vacancy_id})
    r = await client.post(f"/api/chats/{chat_id}/messages", json={"content": "/cv-eval"})
    assert r.status_code == 200, r.text
    assert "## Вакансия" in client.provider.body()["system"]
    # Feature commands stay unavailable even with the context vacancy.
    r = await client.post(f"/api/chats/{chat_id}/messages", json={"content": "/cl-write"})
    assert r.status_code == 409, r.text


async def test_general_chat_saves_draft_to_the_context_vacancy(client) -> None:
    chat_id = await _general(client, context_vacancy_id=client.vacancy_id)
    events = await _send(client, chat_id, "Напиши письмо")
    message_id = events[-1]["message"]["id"]
    r = await client.post(f"/api/chats/{chat_id}/messages/{message_id}/save-draft")
    assert r.status_code == 200, r.text
    assert r.json()["draft"]["text"] == "Ответ"
    assert (await client.get(f"/api/vacancies/{client.vacancy_id}/cover-letter-draft")).json()[
        "text"
    ] == "Ответ"


async def test_vacancy_chat_has_no_context_vacancy(client) -> None:
    chat_id = await _chat(client)
    r = await client.patch(f"/api/chats/{chat_id}", json={"context_vacancy_id": client.vacancy_id})
    assert r.status_code == 422, r.text
    general_id = await _general(client)
    r = await client.patch(f"/api/chats/{general_id}", json={"context_vacancy_id": 999_999})
    assert r.status_code == 404, r.text


# --- memory and extra profile (spec 053) ----------------------------------------------------------


async def _set_context(client, **changes) -> dict:
    doc = (await client.get("/api/llm-context")).json()
    body = {
        key: doc[key] for key in ("memory", "memory_enabled", "profile_extra", "usage", "version")
    }
    body |= changes
    r = await client.put("/api/llm-context", json=body)
    assert r.status_code == 200, r.text
    return r.json()


async def test_memory_and_extra_commands_open_the_editor(client) -> None:
    chat_id = await _chat(client)
    r = await client.post(
        f"/api/chats/{chat_id}/messages", json={"content": "/memory не предлагать геймдев"}
    )
    events = _lines(r)
    assert events[0] == {"open": "memory", "seed": "не предлагать геймдев"}
    note = events[-1]["message"]
    assert (note["role"], note["kind"], note["content"]) == ("note", "memory", "Память")
    assert note["artifact"] == {"target": "memory"}
    detail = (await client.get(f"/api/chats/{chat_id}")).json()
    assert [m["kind"] for m in detail["messages"]] == ["memory"]  # no user message
    assert client.provider.requests == []  # no model call

    r = await client.post(
        f"/api/chats/{chat_id}/messages", json={"content": "/profile-extra Пет-проекты: бот"}
    )
    events = _lines(r)
    assert events[0] == {"open": "profile-extra", "seed": "Пет-проекты: бот"}
    note = events[-1]["message"]
    assert (note["kind"], note["content"]) == ("profile_extra", "Дополнительные сведения профиля")
    assert note["artifact"] == {"target": "profile-extra"}
    # The note is not history: a following request sees no turns from the commands.
    await _send(client, chat_id, "Привет")
    assert [m["role"] for m in client.provider.body()["messages"]] == ["user"]
    help_text = (await _send(client, chat_id, "/help"))[-1]["message"]["content"]
    assert "/memory" in help_text and "/profile-extra" in help_text


async def test_memory_and_extra_go_to_the_next_request(client) -> None:
    await _set_context(
        client, memory="письма всегда на английском", profile_extra="Пет-проект: бот"
    )
    chat_id = await _chat(client)
    await _send(client, chat_id, "Привет")
    system = client.provider.body()["system"]
    assert "письма всегда на английском" in system and "Пет-проект: бот" in system
    assert system.index("## Память пользователя") > system.index(
        "## Дополнительные сведения профиля"
    )
    detail = (await client.get(f"/api/chats/{chat_id}")).json()
    answer = detail["messages"][-1]
    message = (await client.get(f"/api/chats/{chat_id}/messages/{answer['id']}")).json()
    assert message["context"]["blocks"] == ["vacancy", "profile-extra"]
    assert message["context"]["memory"] == {
        "included": True,
        "chars": len("письма всегда на английском"),
        "truncated": False,
    }
    assert message["context"]["profile_extra"]["included"] is True
    assert "Память пользователя" in message["system_prompt"]


async def test_switches_and_boxes_remove_the_blocks(client) -> None:
    await _set_context(
        client,
        memory="уникальная-инструкция-zz",
        memory_enabled=False,
        profile_extra="уникальные-факты-zz",
        usage={"chats": False, "cover_letter": False, "tailor": False, "interview": False},
    )
    chat_id = await _chat(client)
    await _send(client, chat_id, "Привет")
    system = client.provider.body()["system"]
    assert "уникальная-инструкция-zz" not in system and "уникальные-факты-zz" not in system
    detail = (await client.get(f"/api/chats/{chat_id}")).json()
    message = (
        await client.get(f"/api/chats/{chat_id}/messages/{detail['messages'][-1]['id']}")
    ).json()
    assert message["context"]["memory"]["included"] is False
    assert message["context"]["profile_extra"]["included"] is False


async def test_prompt_command_gets_extra_only_from_its_context(client) -> None:
    await _set_context(client, memory="память-текст", profile_extra="факты-текст")
    chat_id = await _chat(client)
    await _send(client, chat_id, "/cv-eval")
    system = client.provider.body()["system"]
    assert "память-текст" in system and "факты-текст" not in system
    await _send(client, chat_id, "/with-extra")
    system = client.provider.body()["system"]
    assert "память-текст" in system and "факты-текст" in system


async def test_clear_keeps_memory_and_extra(client) -> None:
    await _set_context(client, memory="память-текст", profile_extra="факты-текст")
    chat_id = await _chat(client)
    await _send(client, chat_id, "Первый")
    await _send(client, chat_id, "/clear")
    await _send(client, chat_id, "После очистки")
    body = client.provider.body()
    assert len(body["messages"]) == 1
    assert "память-текст" in body["system"] and "факты-текст" in body["system"]
