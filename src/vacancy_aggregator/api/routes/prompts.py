"""The prompt library (spec 050 §6.1): built-ins, own prompts, usages and edits."""

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from vacancy_aggregator.api.deps import ChatStoreDep, LlmStoreDep, PromptStoreDep
from vacancy_aggregator.api.schemas import (
    PromptConfigOut,
    PromptConfigWrite,
    PromptOut,
)
from vacancy_aggregator.config.store import StaleConfigError
from vacancy_aggregator.prompts import (
    CHAT_BASE,
    DEFAULT_PRESET_PROMPT,
    STEP_BUILTINS,
    Library,
    Prompt,
    PromptConfig,
    PromptConfigError,
    Use,
    all_builtins,
    config_data,
)

router = APIRouter(tags=["prompts"])

INVALID = "prompts.yaml не сохранён"


def _invalid(errors: list[str]) -> HTTPException:
    return HTTPException(422, {"message": INVALID, "errors": errors})


def _llm_uses(llm: Any) -> list[Use]:
    uses: list[Use] = []
    for preset in llm.presets:
        uses.append(
            Use(
                preset.prompt or DEFAULT_PRESET_PROMPT,
                label=f"Пресет {preset.id}" + ("" if preset.prompt else " (по умолчанию)"),
            )
        )
    groups: tuple[tuple[str, str, list[Any]], ...] = (
        ("analyst_presets", "analyst", llm.analyst_presets),
        ("interview_presets", "interview", llm.interview_presets),
        ("tailor_presets", "tailor", llm.tailor_presets),
        ("metadata_presets", "metadata", llm.metadata_presets),
    )
    for field, feature, presets in groups:
        for preset in presets:
            for step, builtin_id in STEP_BUILTINS.items():
                if not step.startswith(f"{feature}."):
                    continue
                short = step.split(".", 1)[1]
                ref = preset.prompts.get(short)
                uses.append(
                    Use(
                        ref or builtin_id,
                        step,
                        f"Шаг {short} · {field} {preset.id}" + ("" if ref else " (по умолчанию)"),
                    )
                )
    return uses


def _chat_uses(chat: Any) -> list[Use]:
    uses: list[Use] = [Use(CHAT_BASE, label="Базовая инструкция чата")]
    for command in chat.commands:
        if command.kind == "prompt" and command.prompt:
            uses.append(Use(command.prompt, label=f"Команда /{command.id}"))
    return uses


def _usages(uses: list[Use], library: Library) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for use in uses:
        if library.exists(use.prompt_id):
            out.setdefault(use.prompt_id, []).append(use.label)
    return out


def _out(store: Any, llm: Any, chat: Any) -> PromptConfigOut:
    config = store.load()
    library = Library(tuple(config.prompts))
    # The usages come from the configs in use; errors of prompts.yaml do not hide them.
    uses = [*_llm_uses(llm), *_chat_uses(chat)]
    used = _usages(uses, library)
    prompts: list[PromptOut] = [
        PromptOut(
            id=p.id,
            name=p.name,
            text=p.text,
            requires=list(p.requires),
            builtin=True,
            used_in=used.get(p.id, []),
        )
        for p in all_builtins()
    ]
    prompts += [
        PromptOut(
            id=p.id,
            name=p.name,
            text=p.text,
            requires=list(p.requires),
            builtin=False,
            used_in=used.get(p.id, []),
        )
        for p in config.prompts
    ]
    return PromptConfigOut(prompts=prompts, errors=store.errors, version=store.version())


@router.get("/prompts", response_model=PromptConfigOut)
async def get_prompts(
    store: PromptStoreDep, llm: LlmStoreDep, chat: ChatStoreDep
) -> PromptConfigOut:
    return _out(store, llm.load(), chat.load())


@router.put("/prompts", response_model=PromptConfigOut)
async def save_prompts(
    body: PromptConfigWrite, store: PromptStoreDep, llm: LlmStoreDep, chat: ChatStoreDep
) -> PromptConfigOut:
    try:
        store.check_version(body.version)
        prompts: list[Prompt] = []
        errors: list[str] = []
        for item in body.prompts:
            if item.id.startswith("builtin."):
                errors.append(f"prompts.{item.id}: встроенный промпт нельзя изменить")
                continue
            try:
                prompts.append(Prompt(**item.model_dump()))
            except ValidationError as exc:
                errors.extend(
                    f"prompts.{item.id}: {e['msg'].removeprefix('Value error, ')}"
                    for e in exc.errors()
                )
        if errors:
            raise _invalid(errors)
        library = Library(tuple(prompts))
        uses = [*_llm_uses(llm.load()), *_chat_uses(chat.load())]
        if problems := library.check_uses(uses):
            raise _invalid(problems)
        store.save(config_data(PromptConfig(prompts=prompts)))
    except StaleConfigError as exc:
        raise HTTPException(
            409,
            {
                "message": "prompts.yaml изменился после открытия страницы",
                "errors": ["Загрузите настройки заново и повторите правку."],
                "stale": True,
            },
        ) from exc
    except PromptConfigError as exc:
        raise _invalid(exc.errors) from exc
    return _out(store, llm.load(), chat.load())
