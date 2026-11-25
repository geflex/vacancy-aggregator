"""Cover letters by LLM (spec 015 §7): providers, presets, keys, generation, history."""

import asyncio
import hashlib
import json
import time
from collections.abc import AsyncIterator
from dataclasses import asdict
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from vacancy_aggregator.analyst.graph import DEFAULT_PROMPTS as DEFAULT_ANALYST_PROMPTS
from vacancy_aggregator.api.deps import (
    LlmHttpDep,
    LlmStoreDep,
    ResumesDep,
    SecretStoreDep,
    Session,
    SessionDep,
    SessionFactory,
    SessionFactoryDep,
    SkillStoreDep,
)
from vacancy_aggregator.api.schemas import (
    AnalystPresetIO,
    GenerationDetail,
    GenerationIds,
    GenerationOut,
    GenerationPatch,
    GenerationsPage,
    GenerationSummaryRow,
    InterviewPresetIO,
    LlmConfigOut,
    LlmConfigWrite,
    LlmKeyStatus,
    LlmKeyWrite,
    LlmPresetIO,
    LlmProviderIO,
    MetadataPresetIO,
    TailorPresetIO,
)
from vacancy_aggregator.companies import registry
from vacancy_aggregator.config.store import StaleConfigError
from vacancy_aggregator.cv.model import LANGS
from vacancy_aggregator.db.models import LlmGeneration, Vacancy
from vacancy_aggregator.domain import cover_letter_draft, cv_documents, generations, vacancies
from vacancy_aggregator.domain import cv as cv_domain
from vacancy_aggregator.domain import cv_library as library
from vacancy_aggregator.domain.applications import RESUME_MAX_BYTES
from vacancy_aggregator.domain.cv import CvError
from vacancy_aggregator.interview.prompts import DEFAULT_PROMPTS as DEFAULT_INTERVIEW_PROMPTS
from vacancy_aggregator.llm import resume as resume_files
from vacancy_aggregator.llm.client import stream
from vacancy_aggregator.llm.config import (
    KNOWN_PARAMS,
    AnalystPreset,
    InterviewPreset,
    LlmConfig,
    LlmConfigError,
    MetadataPreset,
    Preset,
    Provider,
    TailorPreset,
)
from vacancy_aggregator.llm.prompt import (
    DEFAULT_SYSTEM_PROMPT,
    PDF_PLACEHOLDER,
    VacancyInput,
    resume_text,
    snapshot_text,
    user_prompt,
)
from vacancy_aggregator.llm.protocols import Delta, Failure, PdfFile, Request, Usage, build_request
from vacancy_aggregator.llm.secrets import SecretStore
from vacancy_aggregator.llm.store import LlmStore, PresetNotFound, config_data
from vacancy_aggregator.metadata.prompts import DEFAULT_PROMPTS as DEFAULT_METADATA_PROMPTS
from vacancy_aggregator.tailor.prompts import DEFAULT_PROMPTS as DEFAULT_TAILOR_PROMPTS

router = APIRouter(tags=["llm"])

# Saves of finished generations survive the request's cancellation (plan §3).
_pending: set[asyncio.Task[None]] = set()


def _invalid(errors: list[str]) -> HTTPException:
    return HTTPException(422, {"message": "llm.yaml не сохранён", "errors": errors})


def _stale() -> HTTPException:
    return HTTPException(
        409,
        {
            "message": "llm.yaml изменился после открытия страницы",
            "errors": ["Загрузите настройки заново и повторите правку."],
            "stale": True,
        },
    )


def _keys(config: LlmConfig, secrets: SecretStore) -> dict[str, LlmKeyStatus]:
    return {p.id: LlmKeyStatus(**asdict(secrets.status(p))) for p in config.providers}


def _config_out(store: LlmStore, secrets: SecretStore) -> LlmConfigOut:
    config = store.load()
    return LlmConfigOut(
        providers=[LlmProviderIO(**p.model_dump()) for p in config.providers],
        presets=[LlmPresetIO(**p.model_dump()) for p in config.presets],
        default_preset=config.default_preset,
        errors=store.errors,
        version=store.version(),
        keys=_keys(config, secrets),
        known_params={k: list(v) for k, v in KNOWN_PARAMS.items()},
        default_system_prompt=DEFAULT_SYSTEM_PROMPT,
        analyst_presets=[AnalystPresetIO(**p.model_dump()) for p in config.analyst_presets],
        default_analyst_preset=config.default_analyst_preset,
        default_analyst_prompts=DEFAULT_ANALYST_PROMPTS,
        interview_presets=[InterviewPresetIO(**p.model_dump()) for p in config.interview_presets],
        default_interview_preset=config.default_interview_preset,
        default_interview_prompts=DEFAULT_INTERVIEW_PROMPTS,
        tailor_presets=[TailorPresetIO(**p.model_dump()) for p in config.tailor_presets],
        default_tailor_preset=config.default_tailor_preset,
        default_tailor_prompts=DEFAULT_TAILOR_PROMPTS,
        metadata_presets=[MetadataPresetIO(**p.model_dump()) for p in config.metadata_presets],
        default_metadata_preset=config.default_metadata_preset,
        default_metadata_prompts=DEFAULT_METADATA_PROMPTS,
    )


@router.get("/llm", response_model=LlmConfigOut)
async def get_config(store: LlmStoreDep, secrets: SecretStoreDep) -> LlmConfigOut:
    return _config_out(store, secrets)


@router.put("/llm", response_model=LlmConfigOut)
async def save_config(
    body: LlmConfigWrite, store: LlmStoreDep, secrets: SecretStoreDep
) -> LlmConfigOut:
    try:
        store.check_version(body.version)
        current = store.load()
        analyst = (
            [AnalystPreset(**p.model_dump()) for p in body.analyst_presets]
            if body.analyst_presets is not None
            else current.analyst_presets
        )
        default_analyst = (
            body.default_analyst_preset or None
            if "default_analyst_preset" in body.model_fields_set
            else current.default_analyst_preset
        )
        interview = (
            [InterviewPreset(**p.model_dump()) for p in body.interview_presets]
            if body.interview_presets is not None
            else current.interview_presets
        )
        default_interview = (
            body.default_interview_preset or None
            if "default_interview_preset" in body.model_fields_set
            else current.default_interview_preset
        )
        tailor = (
            [TailorPreset(**p.model_dump()) for p in body.tailor_presets]
            if body.tailor_presets is not None
            else current.tailor_presets
        )
        default_tailor = (
            body.default_tailor_preset or None
            if "default_tailor_preset" in body.model_fields_set
            else current.default_tailor_preset
        )
        metadata = (
            [MetadataPreset(**p.model_dump()) for p in body.metadata_presets]
            if body.metadata_presets is not None
            else current.metadata_presets
        )
        default_metadata = (
            body.default_metadata_preset or None
            if "default_metadata_preset" in body.model_fields_set
            else current.default_metadata_preset
        )
        config = LlmConfig(
            providers=[Provider(**p.model_dump()) for p in body.providers],
            presets=[Preset(**p.model_dump()) for p in body.presets],
            default_preset=body.default_preset or None,
            analyst_presets=analyst,
            default_analyst_preset=default_analyst,
            interview_presets=interview,
            default_interview_preset=default_interview,
            tailor_presets=tailor,
            default_tailor_preset=default_tailor,
            metadata_presets=metadata,
            default_metadata_preset=default_metadata,
        )
        store.save(config_data(config))
    except StaleConfigError as exc:
        raise _stale() from exc
    except ValidationError as exc:
        raise _invalid([e["msg"].removeprefix("Value error, ") for e in exc.errors()]) from exc
    except LlmConfigError as exc:
        raise _invalid(exc.errors) from exc
    return _config_out(store, secrets)


def _preset(body: LlmPresetIO) -> Preset:
    try:
        return Preset(**body.model_dump())
    except ValidationError as exc:
        raise _invalid([e["msg"].removeprefix("Value error, ") for e in exc.errors()]) from exc


@router.post("/llm/presets", response_model=LlmConfigOut, status_code=201)
async def create_preset(
    body: LlmPresetIO, store: LlmStoreDep, secrets: SecretStoreDep
) -> LlmConfigOut:
    try:
        store.upsert_preset(_preset(body), create=True)
    except LlmConfigError as exc:
        raise _invalid(exc.errors) from exc
    return _config_out(store, secrets)


@router.put("/llm/presets/{preset_id}", response_model=LlmConfigOut)
async def update_preset(
    preset_id: str, body: LlmPresetIO, store: LlmStoreDep, secrets: SecretStoreDep
) -> LlmConfigOut:
    if body.id != preset_id:
        raise _invalid(["id пресета не меняется"])
    try:
        store.upsert_preset(_preset(body), create=False)
    except PresetNotFound as exc:
        raise HTTPException(404, f"нет пресета {preset_id!r}") from exc
    except LlmConfigError as exc:
        raise _invalid(exc.errors) from exc
    return _config_out(store, secrets)


@router.get("/llm/keys", response_model=dict[str, LlmKeyStatus])
async def get_keys(store: LlmStoreDep, secrets: SecretStoreDep) -> dict[str, LlmKeyStatus]:
    return _keys(store.load(), secrets)


def _provider(store: LlmStore, provider_id: str) -> Provider:
    provider = store.load().provider(provider_id)
    if provider is None:
        raise HTTPException(404, f"нет провайдера {provider_id!r}")
    return provider


@router.put("/llm/keys/{provider_id}", response_model=LlmKeyStatus)
async def set_key(
    provider_id: str, body: LlmKeyWrite, store: LlmStoreDep, secrets: SecretStoreDep
) -> LlmKeyStatus:
    provider = _provider(store, provider_id)
    try:
        secrets.set(provider.id, body.value)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return LlmKeyStatus(**asdict(secrets.status(provider)))


@router.delete("/llm/keys/{provider_id}", response_model=LlmKeyStatus)
async def delete_key(provider_id: str, store: LlmStoreDep, secrets: SecretStoreDep) -> LlmKeyStatus:
    provider = _provider(store, provider_id)
    secrets.delete(provider.id)
    return LlmKeyStatus(**asdict(secrets.status(provider)))


# --- generation (spec §4) ------------------------------------------------------------------------


def _effective_preset(config: LlmConfig, preset_id: str | None, overrides: str | None) -> Preset:
    """The preset with the dialog's one-off changes (spec §4.2 p.2)."""
    base = config.preset(preset_id) if preset_id else None
    if preset_id and base is None and not overrides:
        raise HTTPException(422, f"нет пресета {preset_id!r}")
    data: dict[str, Any] = base.model_dump() if base else {"id": preset_id or "custom"}
    if overrides:
        try:
            changes = json.loads(overrides)
        except json.JSONDecodeError as exc:
            raise HTTPException(422, "overrides: невалидный JSON") from exc
        if not isinstance(changes, dict):
            raise HTTPException(422, "overrides: ожидается объект")
        allowed = {"provider", "model", "params", "system_prompt", "pdf_input"}
        data.update({k: v for k, v in changes.items() if k in allowed})
    try:
        return Preset(**data)
    except ValidationError as exc:
        errors = [
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg'].removeprefix('Value error, ')}"
            for e in exc.errors()
        ]
        raise HTTPException(422, {"message": "параметры генерации", "errors": errors}) from exc


async def _vacancy_input(session: Session, vacancy: Vacancy) -> VacancyInput:
    md = vacancy.effective_metadata or {}
    company = md.get("company")
    if isinstance(company, str) and (
        ref := (await registry.refs_of(session, [company])).get(company)
    ):
        company = ref.name  # the canonical name (spec 021 §4.1)
    return VacancyInput(
        title=vacancy.effective_title,
        company=company if isinstance(company, str) else None,
        description=vacancy.effective_description or "",
    )


async def _read_upload(upload: UploadFile) -> bytes:
    content = await upload.read(RESUME_MAX_BYTES + 1)
    if len(content) > RESUME_MAX_BYTES:
        raise HTTPException(422, "резюме: файл больше 10 МБ")
    return content


def _line(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False) + "\n").encode()


async def generation_stream(
    factory: SessionFactory,
    http: httpx.AsyncClient,
    provider: Provider,
    request: Request,
    record: dict[str, Any],
) -> AsyncIterator[bytes]:
    """NDJSON: `{generation_id}`, `{delta}`…, then `{done, usage}` or `{error}` (spec §7).

    Every outcome lands in the history; a client that goes away leaves a `stopped` row with what
    had arrived (spec §4.2 p.5, §5.1).
    """
    async with factory.begin() as session:
        row = await generations.start(session, **record)
        generation_id = row.id
    yield _line({"generation_id": generation_id})

    parts: list[str] = []
    usage = Usage()
    status, error = "stopped", None
    started = time.monotonic()
    try:
        async for event in stream(http, provider.protocol, request):
            if isinstance(event, Delta):
                parts.append(event.text)
                yield _line({"delta": event.text})
            elif isinstance(event, Usage):
                usage = Usage(
                    input_tokens=event.input_tokens
                    if event.input_tokens is not None
                    else usage.input_tokens,
                    output_tokens=event.output_tokens
                    if event.output_tokens is not None
                    else usage.output_tokens,
                )
            elif isinstance(event, Failure):
                status, error = "error", event.message
                break
        else:
            status = "done"
        if status == "done":
            yield _line({"done": True, "usage": asdict(usage)})
        else:
            yield _line({"error": error})
    finally:
        output = "".join(parts)
        duration_ms = round((time.monotonic() - started) * 1000)

        async def save() -> None:
            async with factory.begin() as session:
                await generations.finish(
                    session,
                    generation_id,
                    output=output,
                    status=status,
                    error=error,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    duration_ms=duration_ms,
                )
                # The letter becomes the vacancy's draft (spec 046 §3.2): the user confirmed the
                # replacement before generating; an error leaves the draft as it was.
                vacancy_id = record.get("vacancy_id")
                if status != "error" and output.strip() and isinstance(vacancy_id, int):
                    await cover_letter_draft.upsert(
                        session,
                        vacancy_id,
                        text=output,
                        lang=str(record.get("lang") or "ru"),
                        cv_variant_id=record.get("cv_variant_id"),
                        source="generation",
                        generation_id=generation_id,
                    )

        task = asyncio.create_task(save())
        _pending.add(task)
        task.add_done_callback(_pending.discard)
        await asyncio.shield(task)


@router.post("/vacancies/{vacancy_id}/cover-letter")
async def cover_letter(
    session: SessionDep,
    store: LlmStoreDep,
    secrets: SecretStoreDep,
    skill_store: SkillStoreDep,
    resumes: ResumesDep,
    http: LlmHttpDep,
    factory: SessionFactoryDep,
    vacancy_id: int,
    lang: Annotated[str, Form()],
    preset_id: Annotated[str | None, Form()] = None,
    overrides: Annotated[str | None, Form()] = None,
    cv_variant_id: Annotated[int | None, Form()] = None,
    cv_document_id: Annotated[int | None, Form()] = None,
    cv_snapshot_id: Annotated[int | None, Form()] = None,
    cv_file_id: Annotated[int | None, Form()] = None,
    resume: Annotated[UploadFile | None, File()] = None,
) -> StreamingResponse:
    vacancy = await vacancies.find(session, vacancy_id)
    if vacancy is None:
        raise HTTPException(404, "вакансия не найдена")
    if lang not in LANGS:
        raise HTTPException(422, "язык письма: ru или en")
    inputs = (resume, cv_variant_id, cv_document_id, cv_snapshot_id, cv_file_id)
    if sum(x is not None for x in inputs) != 1:
        raise HTTPException(
            422, "резюме: нужен вариант, TeX-документ, снимок, файл или файл из библиотеки"
        )
    config = store.load()
    preset = _effective_preset(config, preset_id, overrides)
    provider = config.provider(preset.provider)
    if provider is None:
        raise HTTPException(422, f"нет провайдера {preset.provider!r}")
    found = secrets.resolve(provider)
    if found is None:
        raise HTTPException(409, f"не задан ключ API провайдера {provider.title}")

    record: dict[str, Any] = {"vacancy_id": vacancy_id, "cv_variant_id": cv_variant_id}
    pdf = None
    if cv_variant_id is not None:
        try:
            variant = await cv_domain.get_variant(session, cv_variant_id)
        except CvError as exc:
            raise HTTPException(422, "вариант резюме не найден") from exc
        _, _, resolution = await cv_domain.resolve_variant(session, variant, skill_store.load())
        if resolution.errors:
            raise HTTPException(422, "в варианте резюме есть ошибки")
        text = resume_text(resolution.cv)
        record["resume_mode"] = "variant"
    elif cv_snapshot_id is not None:  # the stored resolved CV, without contacts (spec 034 §2)
        try:
            snapshot = await library.get_snapshot(session, cv_snapshot_id)
        except CvError as exc:
            raise HTTPException(422, str(exc)) from exc
        snapshot_cv = snapshot_text(snapshot.resolved)
        if snapshot_cv is None:
            raise HTTPException(422, "у снимка нет итогового резюме для генерации")
        text = snapshot_cv
        record |= {"resume_mode": "snapshot", "resume_filename": snapshot.name}
    elif cv_file_id is not None:  # a library file: TXT/MD text (spec 034 §3)
        try:
            item = await library.get_file(session, cv_file_id)
        except CvError as exc:
            raise HTTPException(422, str(exc)) from exc
        try:
            text = resume_files.library_text(item.filename, resumes.path(item.path).read_bytes())
        except (OSError, resume_files.ResumeFileError) as exc:
            raise HTTPException(422, f"резюме: {exc}") from exc
        record |= {
            "resume_mode": "text",
            "resume_filename": item.filename,
            "resume_sha256": item.sha256,
        }
    else:
        # A TeX document, a `.tex` upload or a resume file: its bytes are parsed by format.
        if cv_document_id is not None:  # its PDF, like a PDF file (spec 020 §5.2)
            try:
                document = await cv_documents.get(session, cv_document_id)
                content, _ = await cv_documents.build(document.body)
            except CvError as exc:
                raise HTTPException(422, f"TeX-документ: {exc}") from exc
            name = cv_documents.pdf_name(document)
        elif resume is not None and cv_documents.is_tex(resume.filename or ""):
            try:  # a `.tex` from the application dialog: its PDF too (spec 020 §5.2)
                stem, body = cv_documents.read_tex(
                    resume.filename or "", await resume.read(cv_documents.MAX_UPLOAD_BYTES + 1)
                )
                content, _ = await cv_documents.build(body)
            except CvError as exc:
                raise HTTPException(422, f"TeX-документ: {exc}") from exc
            name = f"{stem}.pdf"
        else:
            assert resume is not None
            name = resume.filename or "resume"
            content = await _read_upload(resume)
        record |= {"resume_filename": name, "resume_sha256": hashlib.sha256(content).hexdigest()}
        kind = resume_files.kind(name)
        try:
            if kind == "unsupported":
                raise resume_files.ResumeFileError(resume_files.UNSUPPORTED)
            if kind == "pdf" and config.pdf_input(preset):
                pdf = PdfFile(name, content)
                text = PDF_PLACEHOLDER.format(name=name)
                record["resume_mode"] = "pdf"
            else:
                text = (
                    resume_files.pdf_text(content)
                    if kind == "pdf"
                    else resume_files.text_of(content)
                )
                record["resume_mode"] = "text"
        except resume_files.ResumeFileError as exc:
            raise HTTPException(422, f"резюме: {exc}") from exc

    system = preset.system_prompt.strip() or DEFAULT_SYSTEM_PROMPT
    user = user_prompt(await _vacancy_input(session, vacancy), text, lang)
    request = build_request(provider, found[0], preset.model, preset.params, system, user, pdf)
    record |= {
        "preset_id": preset_id,
        "provider_id": provider.id,
        "protocol": provider.protocol,
        "model": preset.model,
        "params": request.sent_params(),
        "system_prompt": system,
        "user_prompt": user,
        "lang": lang,
    }
    return StreamingResponse(
        generation_stream(factory, http, provider, request, record),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# --- history (spec §5) ---------------------------------------------------------------------------


def _out(row: LlmGeneration, title: str | None) -> dict[str, Any]:
    fields = GenerationDetail.model_fields.keys() - {"vacancy_title"}
    return {**{f: getattr(row, f) for f in fields}, "vacancy_title": title}


@router.get("/llm/generations", response_model=GenerationsPage)
async def list_generations(
    session: SessionDep,
    vacancy_id: int | None = None,
    preset_id: str | None = None,
    provider_id: str | None = None,
    model: str | None = None,
    status: str | None = None,
    min_rating: Annotated[int | None, Query(ge=1, le=5)] = None,
    applied: bool | None = None,
    sort: generations.Sort = "date",
    order: generations.Order | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> GenerationsPage:
    filters = generations.Filters(
        vacancy_id=vacancy_id,
        preset_id=preset_id,
        provider_id=provider_id,
        model=model,
        status=status,
        min_rating=min_rating,
        applied=applied,
        sort=sort,
        order=order,
        limit=limit,
        offset=offset,
    )
    rows, total = await generations.list_(session, filters)
    return GenerationsPage(
        items=[GenerationOut(**_out(g, title)) for g, title in rows], total=total
    )


@router.get("/llm/generations/summary", response_model=list[GenerationSummaryRow])
async def generations_summary(session: SessionDep) -> list[GenerationSummaryRow]:
    return [GenerationSummaryRow(**asdict(r)) for r in await generations.summary(session)]


@router.post("/llm/generations/delete", status_code=204)
async def delete_generations(session: SessionDep, body: GenerationIds) -> None:
    await generations.delete_many(session, body.ids)


async def _detail(session: Session, generation_id: int) -> GenerationDetail:
    try:
        row, title = await generations.get(session, generation_id)
    except generations.GenerationNotFound as exc:
        raise HTTPException(404, "генерация не найдена") from exc
    return GenerationDetail(**_out(row, title))


@router.get("/llm/generations/{generation_id}", response_model=GenerationDetail)
async def get_generation(session: SessionDep, generation_id: int) -> GenerationDetail:
    return await _detail(session, generation_id)


@router.patch("/llm/generations/{generation_id}", response_model=GenerationDetail)
async def patch_generation(
    session: SessionDep, generation_id: int, body: GenerationPatch
) -> GenerationDetail:
    try:
        await generations.rate(
            session,
            generation_id,
            rating=body.rating,
            note=body.note,
            set_rating="rating" in body.model_fields_set,
        )
    except generations.GenerationNotFound as exc:
        raise HTTPException(404, "генерация не найдена") from exc
    return await _detail(session, generation_id)


@router.delete("/llm/generations/{generation_id}", status_code=204)
async def delete_generation(session: SessionDep, generation_id: int) -> None:
    await generations.delete_many(session, [generation_id])
