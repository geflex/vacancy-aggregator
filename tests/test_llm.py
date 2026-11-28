"""Spec 015: llm.yaml, keys, prompts, request bodies and streams — no network."""

import json
import os
import stat
from pathlib import Path

import httpx
import pytest
from test_cv import run

from vacancy_aggregator.llm import resume
from vacancy_aggregator.llm.client import stream
from vacancy_aggregator.llm.config import LlmConfigError, Preset, Provider, parse_config
from vacancy_aggregator.llm.prompt import VacancyInput, resume_text, snapshot_text, user_prompt
from vacancy_aggregator.llm.protocols import (
    Delta,
    Failure,
    PdfFile,
    Usage,
    build_request,
    error_message,
    parse_event,
)
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.llm.store import LlmStore, config_data

ROOT = Path(__file__).resolve().parents[1]

ANTHROPIC = Provider(id="anthropic", protocol="anthropic", pdf_input=True)
OPENAI = Provider(id="deepseek", protocol="openai", base_url="https://api.deepseek.com/")

CONFIG = {
    "providers": [
        {"id": "anthropic", "protocol": "anthropic", "pdf_input": True},
        {"id": "ds", "protocol": "openai", "base_url": "https://x/v1", "api_key_env": "DS_KEY"},
    ],
    "presets": [
        {"id": "a", "provider": "anthropic", "model": "claude-sonnet-5-5"},
        {"id": "b", "provider": "ds", "model": "m", "params": {"max_tokens": 10}},
    ],
    "default_preset": "a",
}


# --- config --------------------------------------------------------------------------------------


def test_repo_llm_yaml_is_valid() -> None:
    """Only that the file parses: its providers and presets are the user's, edited from the UI
    (CLAUDE.md, backlog B87)."""
    store = LlmStore(ROOT / "config" / "llm.yaml")
    store.load()
    assert store.errors == []


def test_parse_config_errors() -> None:
    config = parse_config(CONFIG)
    assert config.pdf_input(config.preset("a"))
    assert not config.pdf_input(config.preset("b"))
    assert config.pdf_input(config.preset("b").model_copy(update={"pdf_input": True}))

    bad = {
        "providers": [
            {"id": "x", "protocol": "openai"},
            {"id": "x", "protocol": "anthropic"},
        ],
        "presets": [
            {"id": "p", "provider": "nope", "model": "m"},
            {"id": "q", "provider": "x", "model": "m", "params": {"stream": False, "messages": []}},
        ],
        "default_preset": "zzz",
    }
    with pytest.raises(LlmConfigError) as exc:
        parse_config(bad)
    text = "\n".join(exc.value.errors)
    assert "messages, stream" in text
    with pytest.raises(LlmConfigError) as exc:
        parse_config({**bad, "presets": bad["presets"][:1]})
    text = "\n".join(exc.value.errors)
    assert "повторяется id 'x'" in text
    assert "нужен base_url" in text
    assert "нет провайдера 'nope'" in text
    assert "нет пресета 'zzz'" in text
    with pytest.raises(LlmConfigError):
        parse_config({"providers": [{"id": "Bad Id", "protocol": "openai", "base_url": "u"}]})


# --- metadata fill presets (spec 047 §5.1) -------------------------------------------------------


def test_metadata_presets_parse_and_check() -> None:
    config = parse_config(
        {
            **CONFIG,
            "metadata_presets": [
                {
                    "id": "fill",
                    "provider": "anthropic",
                    "model": "claude-haiku-5-5",
                    "prompts": {"fill": "builtin.metadata.fill"},
                }
            ],
            "default_metadata_preset": "fill",
        }
    )
    preset = config.metadata_preset("fill")
    assert preset is not None and preset.prompts == {"fill": "builtin.metadata.fill"}
    assert config.preset("fill") is None  # the kinds do not mix
    assert config_data(config)["default_metadata_preset"] == "fill"

    bad = {
        **CONFIG,
        "metadata_presets": [
            {"id": "x", "provider": "nope", "model": "m"},
            {"id": "x", "provider": "anthropic", "model": "m"},
        ],
        "default_metadata_preset": "zzz",
    }
    with pytest.raises(LlmConfigError) as exc:
        parse_config(bad)
    text = "\n".join(exc.value.errors)
    assert "metadata_presets: повторяется id 'x'" in text
    assert "metadata_presets.x: нет провайдера 'nope'" in text
    assert "нет пресета дозаполнения 'zzz'" in text
    for wrong in ({"prompts": {"suggest": "x"}}, {"params": {"messages": []}}):
        preset_data = {"id": "y", "provider": "anthropic", "model": "m", **wrong}
        with pytest.raises(LlmConfigError):
            parse_config({**CONFIG, "metadata_presets": [preset_data]})


# --- store ---------------------------------------------------------------------------------------


def test_store_keeps_comments_and_last_valid(tmp_path: Path) -> None:
    path = tmp_path / "llm.yaml"
    path.write_text(
        "# head\nproviders:\n  - id: anthropic  # mine\n    protocol: anthropic\n"
        "presets:\n  - id: a\n    provider: anthropic\n    model: m1\n",
        encoding="utf-8",
    )
    store = LlmStore(path)
    assert store.load().preset("a").model == "m1"

    store.upsert_preset(
        Preset(id="b", provider="anthropic", model="m2", params={"max_tokens": 5}), create=True
    )
    store.upsert_preset(Preset(id="a", provider="anthropic", model="m3"), create=False)
    text = path.read_text(encoding="utf-8")
    assert "# head" in text and "# mine" in text
    assert store.load().preset("a").model == "m3"
    assert store.load().preset("b").params == {"max_tokens": 5}
    with pytest.raises(LlmConfigError):
        store.upsert_preset(Preset(id="b", provider="anthropic", model="x"), create=True)
    with pytest.raises(LlmConfigError):  # unknown provider: the file stays as it was
        store.upsert_preset(Preset(id="c", provider="nope", model="x"), create=True)
    assert path.read_text(encoding="utf-8") == text

    path.write_text("providers: [oops", encoding="utf-8")
    assert store.load().preset("a").model == "m3"  # the last valid config stays
    assert store.errors and "YAML" in store.errors[0]


def test_store_save_whole_document(tmp_path: Path) -> None:
    store = LlmStore(tmp_path / "llm.yaml")
    store.save(CONFIG)
    assert store.load().default_preset == "a"
    v = store.version()
    store.check_version(v)
    store.save({**CONFIG, "default_preset": "b"})
    assert store.load().default_preset == "b"
    with pytest.raises(LlmConfigError):
        store.save({**CONFIG, "default_preset": "zzz"})


def test_inline_prompts_are_rejected() -> None:
    preset = {"id": "a", "provider": "anthropic", "model": "m", "system_prompt": "свой текст"}
    with pytest.raises(LlmConfigError, match="ссылкой prompt"):
        parse_config({**CONFIG, "presets": [preset]})
    step = {
        "id": "t",
        "provider": "anthropic",
        "model": "m",
        "prompts": {"suggest": "свой текст"},
    }
    with pytest.raises(LlmConfigError, match="ссылкой на id"):
        parse_config({**CONFIG, "tailor_presets": [step]})


def test_store_rejects_unknown_prompt(tmp_path: Path) -> None:
    store = LlmStore(tmp_path / "llm.yaml")
    with pytest.raises(LlmConfigError, match="нет промпта 'missing'"):
        store.save(
            {
                **CONFIG,
                "presets": [
                    {"id": "a", "provider": "anthropic", "model": "m", "prompt": "missing"}
                ],
            }
        )


# --- analyst presets (spec 025 §6) ---------------------------------------------------------------


def test_analyst_presets_parse_and_check() -> None:
    config = parse_config(
        {
            **CONFIG,
            "analyst_presets": [
                {
                    "id": "an",
                    "provider": "anthropic",
                    "model": "claude-haiku-5-5",
                    "params": {"temperature": 0},
                    "prompts": {"generate_sql": "builtin.analyst.generate_sql"},
                }
            ],
            "default_analyst_preset": "an",
        }
    )
    preset = config.analyst_preset("an")
    assert preset is not None and preset.prompts == {"generate_sql": "builtin.analyst.generate_sql"}
    assert config.preset("an") is None  # the two kinds do not mix

    bad = {
        **CONFIG,
        "analyst_presets": [
            {"id": "x", "provider": "nope", "model": "m"},
            {"id": "x", "provider": "anthropic", "model": "m"},
        ],
        "default_analyst_preset": "zzz",
    }
    with pytest.raises(LlmConfigError) as exc:
        parse_config(bad)
    text = "\n".join(exc.value.errors)
    assert "analyst_presets: повторяется id 'x'" in text
    assert "analyst_presets.x: нет провайдера 'nope'" in text
    assert "нет пресета аналитика 'zzz'" in text
    for wrong in ({"prompts": {"letter": "x"}}, {"params": {"messages": []}}):
        preset_data = {"id": "y", "provider": "anthropic", "model": "m", **wrong}
        with pytest.raises(LlmConfigError):
            parse_config({**CONFIG, "analyst_presets": [preset_data]})


def test_store_saves_analyst_presets(tmp_path: Path) -> None:
    path = tmp_path / "llm.yaml"
    path.write_text("providers:\n  - id: anthropic\n    protocol: anthropic\n", encoding="utf-8")
    store = LlmStore(path)
    config = parse_config(
        {
            "providers": [{"id": "anthropic", "protocol": "anthropic"}],
            "analyst_presets": [
                {
                    "id": "an",
                    "provider": "anthropic",
                    "model": "m",
                    "prompts": {"generate_sql": "builtin.analyst.generate_sql", "answer": None},
                }
            ],
            "default_analyst_preset": "an",
        }
    )
    store.save(config_data(config))
    text = path.read_text(encoding="utf-8")
    assert "default_analyst_preset: an" in text
    assert "answer" not in text  # an empty prompt is the built-in one, not written
    saved = store.load().analyst_preset("an")
    assert saved is not None and saved.prompts == {"generate_sql": "builtin.analyst.generate_sql"}


# --- interview presets (spec 026 §9) -------------------------------------------------------------


def test_interview_presets_parse_save_and_check(tmp_path: Path) -> None:
    data = {
        "providers": [{"id": "anthropic", "protocol": "anthropic"}],
        "interview_presets": [
            {
                "id": "iv",
                "provider": "anthropic",
                "model": "m",
                "prompts": {"grade": "builtin.interview.grade"},
            }
        ],
        "default_interview_preset": "iv",
    }
    config = parse_config(data)
    preset = config.interview_preset("iv")
    assert preset is not None and preset.prompts == {"grade": "builtin.interview.grade"}
    assert config.analyst_preset("iv") is None  # the kinds do not mix

    path = tmp_path / "llm.yaml"
    path.write_text("providers: []\n", encoding="utf-8")
    store = LlmStore(path)
    store.save(config_data(config))
    assert "default_interview_preset: iv" in path.read_text(encoding="utf-8")
    assert store.load().interview_preset("iv") == preset

    bad = {
        **data,
        "interview_presets": [
            {"id": "x", "provider": "nope", "model": "m"},
            {"id": "x", "provider": "anthropic", "model": "m"},
        ],
        "default_interview_preset": "zzz",
    }
    with pytest.raises(LlmConfigError) as exc:
        parse_config(bad)
    text = "\n".join(exc.value.errors)
    assert "interview_presets: повторяется id 'x'" in text
    assert "interview_presets.x: нет провайдера 'nope'" in text
    assert "нет пресета подготовки 'zzz'" in text
    # A step of the analyst is not one of the interview's.
    wrong = {"id": "y", "provider": "anthropic", "model": "m", "prompts": {"generate_sql": "x"}}
    with pytest.raises(LlmConfigError):
        parse_config({**data, "interview_presets": [wrong]})


# --- tailor presets (spec 037 §4.1) --------------------------------------------------------------


def test_tailor_presets_parse_save_and_check(tmp_path: Path) -> None:
    data = {
        "providers": [{"id": "anthropic", "protocol": "anthropic"}],
        "tailor_presets": [
            {
                "id": "t",
                "provider": "anthropic",
                "model": "m",
                "prompts": {"suggest": "builtin.tailor.suggest"},
            }
        ],
        "default_tailor_preset": "t",
    }
    config = parse_config(data)
    preset = config.tailor_preset("t")
    assert preset is not None and preset.prompts == {"suggest": "builtin.tailor.suggest"}
    assert config.interview_preset("t") is None  # the kinds do not mix

    path = tmp_path / "llm.yaml"
    path.write_text("providers: []\n", encoding="utf-8")
    store = LlmStore(path)
    store.save(config_data(config))
    assert "default_tailor_preset: t" in path.read_text(encoding="utf-8")
    assert store.load().tailor_preset("t") == preset

    bad = {
        **data,
        "tailor_presets": [
            {"id": "x", "provider": "nope", "model": "m"},
            {"id": "x", "provider": "anthropic", "model": "m"},
        ],
        "default_tailor_preset": "zzz",
    }
    with pytest.raises(LlmConfigError) as exc:
        parse_config(bad)
    text = "\n".join(exc.value.errors)
    assert "tailor_presets: повторяется id 'x'" in text
    assert "tailor_presets.x: нет провайдера 'nope'" in text
    assert "нет пресета адаптации 'zzz'" in text
    # The interview's step is not the tailoring's.
    wrong = {"id": "y", "provider": "anthropic", "model": "m", "prompts": {"ask": "x"}}
    with pytest.raises(LlmConfigError):
        parse_config({**data, "tailor_presets": [wrong]})


# --- secrets -------------------------------------------------------------------------------------


def test_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = SecretStore(tmp_path / "data" / "secrets.yaml")
    ds = Provider(id="ds", protocol="openai", base_url="u", api_key_env="DS_KEY")
    monkeypatch.delenv("DS_KEY", raising=False)
    assert not store.status(ds).set
    monkeypatch.setenv("DS_KEY", "env-key-123456")
    assert store.resolve(ds) == ("env-key-123456", "env")
    store.set("ds", "  sk-file-abcdef  ")
    assert store.resolve(ds) == ("sk-file-abcdef", "settings")
    status = store.status(ds)
    assert (status.set, status.last4, status.source) == (True, "cdef", "settings")
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
    store.delete("ds")
    assert store.resolve(ds) == ("env-key-123456", "env")
    with pytest.raises(ValueError):
        store.set("ds", " ")


# --- prompt --------------------------------------------------------------------------------------


def test_resume_text_has_no_contacts() -> None:
    cv = run({}).cv
    text = resume_text(cv)
    assert "Иван Петров" in text
    assert "Acme" in text and "Переработал алгоритм" in text
    assert "@ivan" not in text and "t.me" not in text
    # as the TXT preview: the project apart from the achievements (spec 015 §4.1)
    assert "Проект: Платформа\nДостижения:\n- Переработал алгоритм" in text


def test_snapshot_text() -> None:
    """A snapshot's resume is the same as its variant's, read from the stored `resolved`
    (spec 034 §2); without one there is nothing to generate from."""
    cv = run({}).cv
    assert snapshot_text({"cv": cv.model_dump(mode="json")}) == resume_text(cv)
    assert snapshot_text(None) is None
    assert snapshot_text({}) is None  # a document snapshot or an old one
    assert snapshot_text({"cv": {"nonsense": True}}) is None  # an unreadable one


def test_user_prompt() -> None:
    v = VacancyInput(
        title="Python dev",
        company="Foo",
        description="Пишем API",
    )
    prompt = user_prompt(v, "Резюме тут", "en")
    assert "Должность: Python dev" in prompt
    assert "Компания: Foo" in prompt
    # neither the grade nor the skills: extracted with errors or tags for matching (015 §4.1)
    assert "Грейд" not in prompt and "Навыки" not in prompt
    assert "Пишем API" in prompt
    assert prompt.endswith("английский (English)")
    # the resume goes first, so the prefix is shared between vacancies (spec 015 §4.1)
    assert prompt.startswith("## Резюме\n\nРезюме тут")
    assert prompt.index("## Резюме") < prompt.index("## Вакансия") < prompt.index("## Язык письма")


def test_user_prompt_memory_and_extra_profile() -> None:
    """Spec 053 §4.1: resume → vacancy → extra facts → language → wishes → memory."""
    v = VacancyInput(title="Python dev")
    plain = user_prompt(v, "Резюме тут", "ru")
    assert "Дополнительные сведения" not in plain and "Память пользователя" not in plain
    prompt = user_prompt(
        v,
        "Резюме тут",
        "ru",
        "сделай короче",
        "письма всегда на английском",
        "Пет-проект: бот",
    )
    order = [
        prompt.index("## Резюме"),
        prompt.index("## Вакансия"),
        prompt.index("## Дополнительные сведения профиля"),
        prompt.index("## Язык письма"),
        prompt.index("## Пожелания пользователя"),
        prompt.index("## Память пользователя"),
    ]
    assert order == sorted(order)
    assert "Пет-проект: бот" in prompt and "письма всегда на английском" in prompt
    assert "приоритет у них" in prompt and "факты резюме не меняются" in prompt


# --- resume files --------------------------------------------------------------------------------


def _pdf(text: str | None) -> bytes:
    """A one-page PDF, with a text layer or without."""
    content = f"BT /F1 12 Tf 50 750 Td ({text}) Tj ET".encode() if text else b""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>stream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)


def test_resume_files() -> None:
    assert resume.kind("cv.MD") == "text"
    assert resume.kind("cv.txt") == "text"
    assert resume.kind("cv.pdf") == "pdf"
    assert resume.kind("cv.docx") == "unsupported"
    assert resume.text_of("﻿# Иван".encode()) == "# Иван"
    # a library file: only TXT/MD are readable (spec 034 §3)
    assert resume.library_text("cv.md", "# Иван".encode()) == "# Иван"
    with pytest.raises(resume.ResumeFileError, match="TXT или MD"):
        resume.library_text("cv.pdf", b"%PDF")
    with pytest.raises(resume.ResumeFileError):
        resume.text_of(b"\xff\xfe\x00")
    assert "Python developer" in resume.pdf_text(_pdf("Python developer"))
    with pytest.raises(resume.ResumeFileError, match="текстового слоя"):
        resume.pdf_text(_pdf(None))
    with pytest.raises(resume.ResumeFileError):
        resume.pdf_text(b"not a pdf")


# --- request bodies ------------------------------------------------------------------------------


def test_anthropic_request() -> None:
    pdf = PdfFile("cv.pdf", b"%PDF")
    r = build_request(ANTHROPIC, "sk-1", "claude-x", {"temperature": 0.5}, "SYS", "USER", pdf)
    assert r.url == "https://api.anthropic.com/v1/messages"
    assert r.headers["x-api-key"] == "sk-1"
    assert r.body["max_tokens"] == 1024  # required, default
    assert r.body["system"] == "SYS" and r.body["stream"] is True
    content = r.body["messages"][0]["content"]
    assert content[0]["type"] == "document" and content[0]["source"]["data"] == "JVBERg=="
    assert content[1] == {"type": "text", "text": "USER"}
    assert r.sent_params() == {
        "model": "claude-x",
        "max_tokens": 1024,
        "temperature": 0.5,
        "stream": True,
    }
    assert "sk-1" not in repr(r)

    r = build_request(ANTHROPIC, "k", "m", {"max_tokens": 50, "top_p": None}, "  ", "U")
    assert r.body["max_tokens"] == 50 and "system" not in r.body and "top_p" not in r.body


def test_openai_request() -> None:
    r = build_request(
        OPENAI, "k", "m", {"max_completion_tokens": 9, "reasoning_effort": "low"}, "SYS", "USER"
    )
    assert r.url == "https://api.deepseek.com/chat/completions"
    assert r.headers["authorization"] == "Bearer k"
    assert r.body["messages"] == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "USER"},
    ]
    assert r.body["stream_options"] == {"include_usage": True}
    assert r.body["reasoning_effort"] == "low"

    r = build_request(
        OPENAI, "k", "m", {"stream_options": None}, "", "U", PdfFile("a.pdf", b"%PDF")
    )
    assert "stream_options" not in r.body
    assert r.body["messages"][0]["role"] == "user"  # no empty system message
    part = r.body["messages"][0]["content"][0]
    assert part["file"]["file_data"] == "data:application/pdf;base64,JVBERg=="


# --- stream events -------------------------------------------------------------------------------


def test_parse_events() -> None:
    a = "anthropic"
    assert parse_event(
        a,
        '{"type":"message_start","message":{"usage":{"input_tokens":10,"cache_read_input_tokens":5}}}',
    ) == [Usage(input_tokens=15)]
    assert parse_event(
        a, '{"type":"content_block_delta","delta":{"type":"text_delta","text":"Hi"}}'
    ) == [Delta("Hi")]
    assert (
        parse_event(
            a, '{"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":"x"}}'
        )
        == []
    )
    assert parse_event(a, '{"type":"message_delta","usage":{"output_tokens":7}}') == [
        Usage(output_tokens=7)
    ]
    assert parse_event(
        a, '{"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}'
    ) == [Failure("Overloaded")]
    o = "openai"
    assert parse_event(o, "[DONE]") == []
    assert parse_event(o, '{"choices":[{"delta":{"content":"Hi"}}],"usage":null}') == [Delta("Hi")]
    assert parse_event(o, '{"choices":[{"delta":{"reasoning_content":"x"}}]}') == []
    assert parse_event(o, '{"choices":[],"usage":{"prompt_tokens":3,"completion_tokens":4}}') == [
        Usage(3, 4)
    ]
    assert parse_event(o, '{"error":{"message":"bad"}}') == [Failure("bad")]


def test_error_message() -> None:
    body = json.dumps({"type": "error", "error": {"message": "invalid x-api-key"}}).encode()
    assert error_message(401, body) == "HTTP 401: invalid x-api-key"
    assert error_message(500, b"oops") == "HTTP 500: oops"
    assert error_message(400, json.dumps({"detail": "no"}).encode()) == "HTTP 400: no"


def _sse(*payloads: dict | str) -> bytes:
    return b"".join(
        f"data: {p if isinstance(p, str) else json.dumps(p)}\n\n".encode() for p in payloads
    )


async def test_stream_openai_and_errors() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "bad" in str(request.url):
            return httpx.Response(401, json={"error": {"message": "Incorrect API key"}})
        return httpx.Response(
            200,
            content=_sse(
                {"choices": [{"delta": {"content": "Hello"}}]},
                {"choices": [{"delta": {"content": ", world"}}]},
                {"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 2}},
                "[DONE]",
            ),
            headers={"content-type": "text/event-stream"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        req = build_request(OPENAI, "k", "m", {}, "S", "U")
        events = [e async for e in stream(http, "openai", req)]
        assert events == [Delta("Hello"), Delta(", world"), Usage(1, 2)]
        assert json.loads(seen[0].content)["stream"] is True

        bad = build_request(
            OPENAI.model_copy(update={"base_url": "https://bad"}), "k", "m", {}, "S", "U"
        )
        assert [e async for e in stream(http, "openai", bad)] == [
            Failure("HTTP 401: Incorrect API key")
        ]

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    async with httpx.AsyncClient(transport=httpx.MockTransport(down)) as http:
        events = [e async for e in stream(http, "openai", req)]
        assert (
            len(events) == 1 and isinstance(events[0], Failure) and "refused" in events[0].message
        )
