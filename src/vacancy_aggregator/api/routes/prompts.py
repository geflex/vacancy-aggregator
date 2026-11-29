"""The prompt library (spec 050 §6.1): built-ins, own prompts, usages and edits."""

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from vacancy_aggregator.api.deps import LlmStoreDep, PromptStoreDep
from vacancy_aggregator.api.schemas import (
    PromptConfigOut,
    PromptConfigWrite,
    PromptOut,
)
from vacancy_aggregator.config.store import StaleConfigError
from vacancy_aggregator.llm.config import LlmConfig, prompt_binding_errors, prompt_uses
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


def _uses(config: LlmConfig) -> list[Use]:
    """Every place a prompt is chosen, including the built-in step prompts (055 §6.2)."""
    uses: list[Use] = [Use(CHAT_BASE, label="Базовая инструкция чата")]
    uses.extend(prompt_uses(config))
    for command in config.commands:
        if command.prompt:
            continue
        if command.kind == "cover_letter":
            uses.append(
                Use(
                    DEFAULT_PRESET_PROMPT,
                    label=f"commands.{command.id} (по умолчанию)",
                )
            )
        for step in command.steps:
            if command.steps[step].prompt:
                continue
            builtin_id = STEP_BUILTINS.get(f"{command.kind}.{step}")
            if builtin_id:
                uses.append(
                    Use(
                        builtin_id,
                        f"{command.kind}.{step}",
                        f"Шаг {step} · commands.{command.id} (по умолчанию)",
                    )
                )
    return uses


def _usages(uses: list[Use], library: Library) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for use in uses:
        if library.exists(use.prompt_id):
            out.setdefault(use.prompt_id, []).append(use.label)
    return out


def _out(store: Any, llm: LlmConfig) -> PromptConfigOut:
    config = store.load()
    library = Library(tuple(config.prompts))
    # The usages come from the config in use; errors of prompts.yaml do not hide them.
    used = _usages(_uses(llm), library)
    prompts: list[PromptOut] = [
        PromptOut(
            id=p.id,
            name=p.name,
            text=p.text,
            requires=list(p.requires),
            for_=list(p.for_),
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
            for_=list(p.for_),
            builtin=False,
            used_in=used.get(p.id, []),
        )
        for p in config.prompts
    ]
    return PromptConfigOut(prompts=prompts, errors=store.errors, version=store.version())


@router.get("/prompts", response_model=PromptConfigOut)
async def get_prompts(store: PromptStoreDep, llm: LlmStoreDep) -> PromptConfigOut:
    return _out(store, llm.load())


@router.put("/prompts", response_model=PromptConfigOut)
async def save_prompts(
    body: PromptConfigWrite, store: PromptStoreDep, llm: LlmStoreDep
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
        llm_config = llm.load()
        if problems := library.check_uses(_uses(llm_config)):
            raise _invalid(problems)
        if problems := prompt_binding_errors(llm_config, library):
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
    return _out(store, llm.load())
