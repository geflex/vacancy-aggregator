"""Spec 015 over the API: llm.yaml, keys, streamed generation, history — provider mocked."""

import json
from pathlib import Path

import httpx
import pytest
from test_cv_db import PROFILE, SETTINGS, SKILLS
from test_llm import _pdf

from vacancy_aggregator.connectors.base import NormalizedVacancy
from vacancy_aggregator.domain import vacancies
from vacancy_aggregator.domain.sources import sync_sources
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.llm.store import LlmStore

pytestmark = pytest.mark.db

LLM = """\
# my commands
providers:
  - id: anthropic
    protocol: anthropic
    pdf_input: true
    models: [claude-sonnet-5-5, claude-haiku-5-5]
  - id: ds
    protocol: openai
    base_url: https://ds.test/v1
    api_key_env: DS_TEST_KEY
commands:
  - id: a
    kind: cover_letter
    provider: anthropic
    model: claude-sonnet-5-5
    params: {max_tokens: 300}
  - id: d
    kind: cover_letter
    provider: ds
    model: ds-chat
  - id: t
    kind: tailor
    provider: anthropic
    model: claude-haiku-5-5
defaults:
  cover_letter: a
  tailor: t
  chat: {provider: anthropic, model: claude-sonnet-5-5}
"""


def _sse(*payloads: dict | str) -> bytes:
    return b"".join(
        f"data: {p if isinstance(p, str) else json.dumps(p)}\n\n".encode() for p in payloads
    )


class Provider:
    """A fake of both protocols; remembers the requests."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.fail: str | None = None

    def body(self, i: int = -1) -> dict:
        return json.loads(self.requests[i].content)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail:
            return httpx.Response(400, json={"error": {"message": self.fail}})
        if "anthropic" in str(request.url):
            content = _sse(
                {"type": "message_start", "message": {"usage": {"input_tokens": 100}}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Добрый "}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "день"}},
                {"type": "message_delta", "usage": {"output_tokens": 5}},
                {"type": "message_stop"},
            )
        else:
            content = _sse(
                {"choices": [{"delta": {"content": "Hello"}}]},
                {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 1}},
                "[DONE]",
            )
        return httpx.Response(200, content=content, headers={"content-type": "text/event-stream"})


@pytest.fixture
async def client(db, tmp_path: Path, monkeypatch):
    from vacancy_aggregator.api.app import create_app
    from vacancy_aggregator.api.deps import (
        get_llm_http,
        get_resumes,
        get_session,
        get_session_factory,
        get_skill_store,
    )
    from vacancy_aggregator.domain.applications import ResumeStore
    from vacancy_aggregator.llm.secrets import get_secret_store
    from vacancy_aggregator.llm.store import get_llm_store
    from vacancy_aggregator.skills import SkillStore

    (tmp_path / "skills.yaml").write_text(SKILLS, encoding="utf-8")
    skills = SkillStore(tmp_path / "skills.yaml")
    monkeypatch.setattr(vacancies, "current_registry", skills.load)
    (tmp_path / "llm.yaml").write_text(LLM, encoding="utf-8")
    llm = LlmStore(tmp_path / "llm.yaml")
    secrets = SecretStore(tmp_path / "data" / "secrets.yaml")
    monkeypatch.delenv("DS_TEST_KEY", raising=False)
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
    app.dependency_overrides[get_secret_store] = lambda: secrets
    app.dependency_overrides[get_llm_http] = lambda: http
    async with db.begin() as s:
        await sync_sources(s, SETTINGS)
        item = NormalizedVacancy(
            external_id="1",
            title="Python-разработчик",
            description_text="Пишем сервисы на FastAPI",
            metadata={"company": "Globex", "skills": [{"name": "FastAPI"}]},
        )
        await vacancies.upsert_vacancy(s, "hh", item, {})
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.provider = provider  # type: ignore[attr-defined]
        c.llm_path = tmp_path / "llm.yaml"  # type: ignore[attr-defined]
        c.secrets = secrets  # type: ignore[attr-defined]
        yield c
    await http.aclose()


def lines(r: httpx.Response) -> list[dict]:
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in r.text.splitlines() if line]


async def _variant(client) -> int:
    await client.put("/api/cv/profile", json={"document": PROFILE, "version": 1})
    r = await client.post("/api/cv/variants", json={"name": "Senior", "overrides": {"lang": "ru"}})
    return r.json()["id"]


async def test_config_commands_and_keys(client) -> None:
    cfg = (await client.get("/api/llm")).json()
    assert [c["id"] for c in cfg["commands"]] == ["a", "d", "t"]
    assert cfg["keys"]["anthropic"] == {"set": False, "last4": None, "source": None}
    assert "reasoning_effort" in cfg["known_params"]["openai"]
    assert cfg["defaults"]["tailor"] == "t"
    assert [m["id"] for m in cfg["providers"][0]["models"]] == [
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
    ]

    r = await client.put("/api/llm/keys/anthropic", json={"value": "sk-ant-secret-WXYZ"})
    assert r.json() == {"set": True, "last4": "WXYZ", "source": "settings"}
    assert "sk-ant-secret" not in (await client.get("/api/llm")).text
    assert "sk-ant" not in client.llm_path.read_text(encoding="utf-8")
    assert (await client.put("/api/llm/keys/nope", json={"value": "x"})).status_code == 404

    whole = {k: cfg[k] for k in ("providers", "commands", "defaults", "limits", "version")}
    commands = [
        *whole["commands"],
        {
            "id": "a2",
            "kind": "cover_letter",
            "provider": "anthropic",
            "model": "claude-sonnet-5-5",
            "params": {"top_k": 5},
        },
    ]
    r = await client.put(
        "/api/llm",
        json={
            **whole,
            "commands": commands,
            "defaults": {**whole["defaults"], "cover_letter": "a2"},
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["defaults"]["cover_letter"] == "a2"
    assert [c["id"] for c in r.json()["commands"]] == ["a", "d", "t", "a2"]
    # Stale version and an unknown default are refused.
    assert (
        await client.put("/api/llm", json={**whole, "version": cfg["version"]})
    ).status_code == 409
    bad = await client.put(
        "/api/llm",
        json={
            **whole,
            "version": None,
            "defaults": {**whole["defaults"], "cover_letter": "zzz"},
        },
    )
    assert bad.status_code == 422
    bad = await client.put(
        "/api/llm",
        json={
            **whole,
            "version": None,
            "commands": [{**commands[0], "params": {"stream": 1}}],
        },
    )
    assert bad.status_code == 422 and "stream" in str(bad.json())
    assert "# my commands" in client.llm_path.read_text(encoding="utf-8")


async def test_generate_by_variant_history_and_apply(client) -> None:
    variant = await _variant(client)
    form = {"lang": "en", "command_id": "a", "cv_variant_id": str(variant)}
    r = await client.post("/api/vacancies/1/cover-letter", data=form)
    assert r.status_code == 409  # no key yet
    client.secrets.set("anthropic", "sk-ant-0000")

    events = lines(await client.post("/api/vacancies/1/cover-letter", data=form))
    gid = events[0]["generation_id"]
    assert [e.get("delta") for e in events[1:3]] == ["Добрый ", "день"]
    assert events[-1] == {"done": True, "usage": {"input_tokens": 100, "output_tokens": 5}}

    sent = client.provider.body()
    assert client.provider.requests[-1].headers["x-api-key"] == "sk-ant-0000"
    assert sent["model"] == "claude-sonnet-5-5" and sent["max_tokens"] == 300
    prompt = sent["messages"][0]["content"][-1]["text"]
    assert "Python-разработчик" in prompt and "Globex" in prompt and "FastAPI" in prompt
    assert "Иван Петров" in prompt and "английский" in prompt

    g = (await client.get(f"/api/llm/generations/{gid}")).json()
    assert (g["status"], g["output"], g["input_tokens"], g["output_tokens"]) == (
        "done",
        "Добрый день",
        100,
        5,
    )
    assert g["resume_mode"] == "variant" and g["vacancy_title"] == "Python-разработчик"
    assert g["prompt_id"] is None  # the built-in letter prompt
    assert g["params"]["max_tokens"] == 300 and "messages" not in g["params"]
    assert "sk-ant" not in json.dumps(g)

    r = await client.patch(f"/api/llm/generations/{gid}", json={"rating": 4, "note": "норм"})
    assert (r.json()["rating"], r.json()["note"]) == (4, "норм")
    assert (
        await client.patch(f"/api/llm/generations/{gid}", json={"rating": 6})
    ).status_code == 422

    # One-off overrides: another provider and parameters, not saved anywhere.
    client.secrets.set("ds", "ds-key-1234")
    overrides = {"provider": "ds", "model": "ds-x", "params": {"temperature": 0.2}}
    events = lines(
        await client.post(
            "/api/vacancies/1/cover-letter", data={**form, "overrides": json.dumps(overrides)}
        )
    )
    assert events[1] == {"delta": "Hello"}
    sent = client.provider.body()
    assert sent["model"] == "ds-x" and sent["temperature"] == 0.2
    assert sent["stream_options"] == {"include_usage": True}

    page = (await client.get("/api/llm/generations", params={"vacancy_id": 1})).json()
    assert page["total"] == 2 and page["items"][0]["model"] == "ds-x"
    rated = (await client.get("/api/llm/generations", params={"min_rating": 4})).json()
    assert [i["id"] for i in rated["items"]] == [gid]

    async def models(**params: str) -> list[str]:
        r = await client.get("/api/llm/generations", params=params)
        return [i["model"] for i in r.json()["items"]]

    # Sorting by a column: its first direction by default, the unrated one last either way.
    assert await models(order="asc") == ["claude-sonnet-5-5", "ds-x"]
    assert await models(sort="command") == ["claude-sonnet-5-5", "ds-x"]
    assert await models(sort="command", order="desc") == ["ds-x", "claude-sonnet-5-5"]
    assert await models(sort="rating", order="asc") == ["claude-sonnet-5-5", "ds-x"]
    summary = (await client.get("/api/llm/generations/summary")).json()
    assert {(s["model"], s["count"], s["avg_rating"]) for s in summary} == {
        ("claude-sonnet-5-5", 1, 4.0),
        ("ds-x", 1, None),
    }

    r = await client.post(
        "/api/vacancies/1/application",
        data={
            "cv_variant_id": str(variant),
            "cover_letter": "Добрый день",
            "generation_id": str(gid),
        },
    )
    assert r.status_code == 201, r.text
    assert (await client.get(f"/api/llm/generations/{gid}")).json()["applied"] is True

    other = page["items"][0]["id"]
    assert (await client.delete(f"/api/llm/generations/{other}")).status_code == 204
    assert (await client.get("/api/llm/generations")).json()["total"] == 1


async def test_generate_by_file(client) -> None:
    client.secrets.set("anthropic", "sk-ant-0000")
    client.secrets.set("ds", "ds-key-1234")

    md = {"resume": ("cv.md", "# Иван\nPython, 5 лет".encode(), "text/markdown")}
    events = lines(
        await client.post(
            "/api/vacancies/1/cover-letter", data={"lang": "ru", "command_id": "a"}, files=md
        )
    )
    assert "Python, 5 лет" in client.provider.body()["messages"][0]["content"][-1]["text"]
    g = (await client.get(f"/api/llm/generations/{events[0]['generation_id']}")).json()
    assert (g["resume_mode"], g["resume_filename"]) == ("text", "cv.md") and g["resume_sha256"]

    pdf = {"resume": ("cv.pdf", _pdf("Python developer"), "application/pdf")}
    lines(
        await client.post(
            "/api/vacancies/1/cover-letter", data={"lang": "ru", "command_id": "a"}, files=pdf
        )
    )
    content = client.provider.body()["messages"][0]["content"]
    assert content[0]["type"] == "document"  # anthropic takes the PDF as a file
    assert "cv.pdf" in content[1]["text"]

    lines(
        await client.post(
            "/api/vacancies/1/cover-letter", data={"lang": "ru", "command_id": "d"}, files=pdf
        )
    )
    user = client.provider.body()["messages"][-1]["content"]
    assert isinstance(user, str) and "Python developer" in user  # text extracted locally

    for files, message in (
        ({"resume": ("cv.docx", b"PK", "application/octet-stream")}, "PDF, TXT, MD или TEX"),
        ({"resume": ("scan.pdf", _pdf(None), "application/pdf")}, "текстового слоя"),
    ):
        r = await client.post(
            "/api/vacancies/1/cover-letter", data={"lang": "ru", "command_id": "d"}, files=files
        )
        assert r.status_code == 422 and message in r.text


async def test_generate_by_snapshot_and_library_file(client, db, monkeypatch) -> None:
    """Spec 034: a snapshot's resolved CV and a library TXT/MD file feed the generation."""
    from vacancy_aggregator.cv import latex
    from vacancy_aggregator.db.models import CvSnapshot

    async def build(source: str, timeout_s: float = 0) -> bytes:
        return b"%PDF-1.5\n" + source.encode()[-200:]

    monkeypatch.setattr(latex, "build", build)
    client.secrets.set("anthropic", "sk-ant-0000")
    variant = await _variant(client)

    # The same resume text as the variant: from the stored `resolved`, without contacts.
    lines(
        await client.post(
            "/api/vacancies/1/cover-letter",
            data={"lang": "ru", "command_id": "a", "cv_variant_id": str(variant)},
        )
    )
    variant_prompt = client.provider.body()["messages"][0]["content"][-1]["text"]

    taken = await client.post(f"/api/cv/variants/{variant}/snapshot", json={"name": "Снимок"})
    assert taken.status_code == 201, taken.text
    snapshot = taken.json()["snapshot"]
    assert snapshot["has_resolved"]
    assert (await client.get("/api/cv/snapshots")).json()[0]["has_resolved"]

    events = lines(
        await client.post(
            "/api/vacancies/1/cover-letter",
            data={"lang": "ru", "command_id": "a", "cv_snapshot_id": str(snapshot["id"])},
        )
    )
    prompt = client.provider.body()["messages"][0]["content"][-1]["text"]
    assert prompt.split("## Вакансия")[0] == variant_prompt.split("## Вакансия")[0]
    g = (await client.get(f"/api/llm/generations/{events[0]['generation_id']}")).json()
    assert (g["resume_mode"], g["resume_filename"]) == ("snapshot", "Снимок")

    # A snapshot with no resolved CV (a document snapshot or an old one): refused.
    async with db.begin() as s:
        row = await s.get(CvSnapshot, snapshot["id"])
        assert row is not None
        row.resolved = None
    r = await client.post(
        "/api/vacancies/1/cover-letter",
        data={"lang": "ru", "command_id": "a", "cv_snapshot_id": str(snapshot["id"])},
    )
    assert r.status_code == 422 and "итогового резюме" in r.text

    # A library TXT/MD file: as text, with the file's name and hash.
    uploaded = await client.post(
        "/api/cv/files", files={"file": ("old.md", "Go, 3 года".encode(), "text/markdown")}
    )
    assert uploaded.status_code == 201, uploaded.text
    file_id = uploaded.json()["id"]
    events = lines(
        await client.post(
            "/api/vacancies/1/cover-letter",
            data={"lang": "ru", "command_id": "a", "cv_file_id": str(file_id)},
        )
    )
    assert "Go, 3 года" in client.provider.body()["messages"][0]["content"][-1]["text"]
    g = (await client.get(f"/api/llm/generations/{events[0]['generation_id']}")).json()
    assert (g["resume_mode"], g["resume_filename"]) == ("text", "old.md") and g["resume_sha256"]

    # A library PDF — not readable for generation (spec 034 §3).
    pdf = await client.post(
        "/api/cv/files", files={"file": ("base.pdf", b"%PDF-1.4 mine", "application/pdf")}
    )
    r = await client.post(
        "/api/vacancies/1/cover-letter",
        data={"lang": "ru", "command_id": "a", "cv_file_id": str(pdf.json()["id"])},
    )
    assert r.status_code == 422 and "TXT или MD" in r.text

    # Two inputs at once.
    both = {
        "lang": "ru",
        "command_id": "a",
        "cv_snapshot_id": str(snapshot["id"]),
        "cv_file_id": str(file_id),
    }
    assert (await client.post("/api/vacancies/1/cover-letter", data=both)).status_code == 422


async def test_generate_by_document(client, monkeypatch) -> None:
    """A TeX document's PDF goes like a PDF file (spec 020 §5.2)."""
    from vacancy_aggregator.cv import latex

    async def build(source: str, timeout_s: float = 0) -> bytes:
        return _pdf("TeX resume: Python")

    monkeypatch.setattr(latex, "build", build)
    client.secrets.set("ds", "ds-key-1234")
    doc = (await client.post("/api/cv/documents", json={"origin": "empty", "name": "Моё"})).json()
    form = {"lang": "ru", "command_id": "d", "cv_document_id": str(doc["id"])}
    events = lines(await client.post("/api/vacancies/1/cover-letter", data=form))
    user = client.provider.body()["messages"][-1]["content"]
    assert "TeX resume: Python" in user
    g = (await client.get(f"/api/llm/generations/{events[0]['generation_id']}")).json()
    assert (g["resume_mode"], g["resume_filename"]) == ("text", "Моё.pdf")
    both = {**form, "cv_variant_id": "1"}
    assert (await client.post("/api/vacancies/1/cover-letter", data=both)).status_code == 422

    # A `.tex` from the application dialog's «Файл» mode — its PDF as well.
    tex = {"resume": ("my cv.tex", b"\\documentclass{article}", "text/x-tex")}
    data = {"lang": "ru", "command_id": "d"}
    events = lines(await client.post("/api/vacancies/1/cover-letter", data=data, files=tex))
    g = (await client.get(f"/api/llm/generations/{events[0]['generation_id']}")).json()
    assert (g["resume_mode"], g["resume_filename"]) == ("text", "my cv.pdf")
    bad = {"resume": ("cv.tex", "Привет".encode("cp1251"), "text/x-tex")}
    r = await client.post("/api/vacancies/1/cover-letter", data=data, files=bad)
    assert r.status_code == 422 and "UTF-8" in r.text


async def test_provider_error_is_kept(client) -> None:
    client.secrets.set("anthropic", "sk-ant-0000")
    client.provider.fail = "temperature: unsupported parameter"
    md = {"resume": ("cv.txt", b"Python", "text/plain")}
    events = lines(
        await client.post(
            "/api/vacancies/1/cover-letter", data={"lang": "ru", "command_id": "a"}, files=md
        )
    )
    assert events[-1] == {"error": "HTTP 400: temperature: unsupported parameter"}
    g = (await client.get(f"/api/llm/generations/{events[0]['generation_id']}")).json()
    assert g["status"] == "error" and "unsupported" in g["error"]


async def test_stopped_stream_is_kept(db, tmp_path) -> None:
    """A client that goes away: the generator is closed mid-stream (spec §4.2 p.5)."""
    from vacancy_aggregator.api.routes.llm import generation_stream
    from vacancy_aggregator.domain import generations
    from vacancy_aggregator.llm.config import Provider as P
    from vacancy_aggregator.llm.protocols import build_request

    provider = P(id="anthropic", protocol="anthropic")
    fake = Provider()
    request = build_request(provider, "k", "m", {}, "S", "U")
    record = {
        "resume_mode": "text",
        "provider_id": "anthropic",
        "protocol": "anthropic",
        "model": "m",
        "lang": "ru",
    }
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
        gen = generation_stream(db, http, provider, request, record)
        first = json.loads(await anext(gen))
        assert json.loads(await anext(gen)) == {"delta": "Добрый "}
        await gen.aclose()
    async with db() as s:
        row, _ = await generations.get(s, first["generation_id"])
    assert (row.status, row.output) == ("stopped", "Добрый ")
