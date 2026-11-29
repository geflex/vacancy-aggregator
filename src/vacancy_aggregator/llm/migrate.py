"""`va llm migrate`: old `llm.yaml` presets and `chat.yaml` into the single new config.

Spec 055 §10. The old files are kept as `*.bak`; the conversion is pure, so the CLI and the
tests share it.
"""

from __future__ import annotations

import copy
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ruamel.yaml.error import YAMLError

from vacancy_aggregator.config.loader import make_yaml
from vacancy_aggregator.config.store import to_plain
from vacancy_aggregator.llm.config import parse_config

FEATURE_KINDS: tuple[str, ...] = (
    "cover_letter",
    "analyst",
    "interview",
    "tailor",
    "metadata",
)
PRESET_SECTIONS: dict[str, str] = {
    "cover_letter": "presets",
    "analyst": "analyst_presets",
    "interview": "interview_presets",
    "tailor": "tailor_presets",
    "metadata": "metadata_presets",
}
DEFAULT_SECTIONS: dict[str, str] = {
    "cover_letter": "default_preset",
    "analyst": "default_analyst_preset",
    "interview": "default_interview_preset",
    "tailor": "default_tailor_preset",
    "metadata": "default_metadata_preset",
}
CHAT_KINDS = ("prompt", "cover_letter", "tailor", "interview", "feed_review")

HEADER = """\
# Провайдеры, команды и умолчания LLM (спека 055).
# Файл редактируется вручную или из UI (Настройки → LLM); комментарии сохраняются.
# Ключей API здесь нет: они вводятся в UI (data/secrets.yaml) или берутся из api_key_env.
# Команда сама задаёт провайдера, модель, параметры и промпты шагов; у провайдера — умолчания
# параметров и список моделей.
"""


class MigrationError(Exception):
    pass


@dataclass
class Migration:
    data: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9_.-]+", "-", value.lower()).strip("-")
    return slug or "x"


def _unique(base: str, taken: set[str]) -> str:
    candidate = base
    index = 2
    while candidate in taken:
        candidate = f"{base}-{index}"
        index += 1
    taken.add(candidate)
    return candidate


def _presets(llm: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    section = PRESET_SECTIONS[kind]
    items = llm.get(section)
    return (
        [copy.deepcopy(item) for item in items if isinstance(item, dict)]
        if isinstance(items, list)
        else []
    )


def _preset_map(llm: dict[str, Any], kind: str) -> dict[str, dict[str, Any]]:
    return {str(p.get("id")): p for p in _presets(llm, kind) if p.get("id")}


def _default_preset_id(llm: dict[str, Any], kind: str) -> str | None:
    value = llm.get(DEFAULT_SECTIONS[kind])
    return str(value) if value else None


def _chosen_preset(llm: dict[str, Any], kind: str, chosen: str | None) -> dict[str, Any] | None:
    presets = _preset_map(llm, kind)
    if chosen and chosen in presets:
        return presets[chosen]
    default = _default_preset_id(llm, kind)
    if default and default in presets:
        return presets[default]
    return next(iter(presets.values()), None)


def _steps(preset: dict[str, Any]) -> dict[str, dict[str, Any]]:
    prompts = preset.get("prompts")
    out: dict[str, dict[str, Any]] = {}
    if isinstance(prompts, dict):
        for step, ref in prompts.items():
            if ref:
                out[str(step)] = {"prompt": str(ref)}
    return out


def _command_from_preset(kind: str, preset: dict[str, Any], command_id: str) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": command_id,
        "kind": kind,
        "name": str(preset.get("name") or preset.get("id") or command_id),
        "provider": preset.get("provider"),
        "model": preset.get("model"),
    }
    if preset.get("params"):
        data["params"] = copy.deepcopy(preset["params"])
    if kind == "cover_letter":
        if preset.get("prompt"):
            data["prompt"] = preset["prompt"]
        data["in_chat"] = False
    else:
        if steps := _steps(preset):
            data["steps"] = steps
        data["in_chat"] = False
    return {k: v for k, v in data.items() if v not in (None, "", {}, [])}


def _general_target(llm: dict[str, Any], preset_id: str | None) -> tuple[str | None, str | None]:
    presets = {str(p.get("id")): p for p in llm.get("presets") or [] if isinstance(p, dict)}
    chosen = presets.get(preset_id or "") or next(iter(presets.values()), None)
    if not chosen:
        return None, None
    return chosen.get("provider"), chosen.get("model")


def _chat_command(
    old: dict[str, Any],
    llm: dict[str, Any],
) -> tuple[dict[str, Any], str | None]:
    """A `chat.yaml` command as the new one; the second item is the old preset id it consumed."""
    kind = str(old.get("kind") or "prompt")
    if kind not in CHAT_KINDS:
        raise MigrationError(f"команда /{old.get('id')}: неизвестный вид {kind!r}")
    data: dict[str, Any] = {"id": old.get("id"), "kind": kind, "in_chat": True}
    if old.get("name"):
        data["name"] = old["name"]
    if old.get("description"):
        data["description"] = old["description"]
    if old.get("enabled") is False:
        data["enabled"] = False
    if kind == "feed_review":
        data["provider"] = old.get("provider")
        data["model"] = old.get("model")
        if old.get("params"):
            data["params"] = copy.deepcopy(old["params"])
        prompts = old.get("prompts") or {}
        data["steps"] = {str(step): {"prompt": str(ref)} for step, ref in prompts.items() if ref}
        if old.get("review") is not None:
            data["review"] = copy.deepcopy(old["review"])
        data["in_chat"] = False
    elif kind == "prompt":
        if old.get("prompt"):
            data["prompt"] = old["prompt"]
        if old.get("context"):
            data["context"] = list(old["context"])
        if old.get("history") is False:
            data["history"] = False
        preset = (
            _chosen_preset(llm, "cover_letter", str(old["preset"])) if old.get("preset") else None
        )
        if preset:
            data["provider"] = preset.get("provider")
            data["model"] = preset.get("model")
            if preset.get("params"):
                data["params"] = copy.deepcopy(preset["params"])
    else:
        preset = _chosen_preset(llm, kind, str(old["preset"]) if old.get("preset") else None)
        if preset is None:
            raise MigrationError(
                f"команда /{old.get('id')}: нет пресета {old.get('preset') or 'по умолчанию'} "
                f"для вида {kind}"
            )
        data["provider"] = preset.get("provider")
        data["model"] = preset.get("model")
        if preset.get("params"):
            data["params"] = copy.deepcopy(preset["params"])
        if kind == "cover_letter":
            if preset.get("prompt"):
                data["prompt"] = preset["prompt"]
            if old.get("lang") and old["lang"] != "auto":
                data["lang"] = old["lang"]
        elif steps := _steps(preset):
            data["steps"] = steps
    return {k: v for k, v in data.items() if v not in (None, "", {}, [])}, None


def _providers(llm: dict[str, Any], chat: dict[str, Any] | None) -> list[dict[str, Any]]:
    models_by_provider: dict[str, list[dict[str, Any]]] = {}
    for kind in FEATURE_KINDS:
        for preset in _presets(llm, kind):
            provider = preset.get("provider")
            model = preset.get("model")
            if not provider or not model:
                continue
            bucket = models_by_provider.setdefault(str(provider), [])
            if all(item["id"] != model for item in bucket):
                bucket.append({"id": str(model)})
            if preset.get("pdf_input") is True:
                entry = next(item for item in bucket if item["id"] == model)
                entry["pdf_input"] = True
    for command in (chat or {}).get("commands") or []:
        if not isinstance(command, dict):
            continue
        provider, model = command.get("provider"), command.get("model")
        if provider and model:
            bucket = models_by_provider.setdefault(str(provider), [])
            if all(item["id"] != model for item in bucket):
                bucket.append({"id": str(model)})
    out: list[dict[str, Any]] = []
    for provider in llm.get("providers") or []:
        if not isinstance(provider, dict):
            continue
        item = copy.deepcopy(provider)
        extra = models_by_provider.get(str(provider.get("id")), [])
        # Merge the old explicit models with the ones collected from presets.
        models = [copy.deepcopy(m) for m in provider.get("models") or [] if isinstance(m, dict)]
        known = {str(m.get("id")) for m in models}
        for model in extra:
            if model["id"] not in known:
                models.append(model)
        if models:
            item["models"] = models
        if not item.get("params"):
            item.pop("params", None)
        out.append(item)
    return out


def convert(llm: dict[str, Any], chat: dict[str, Any] | None = None) -> Migration:
    """The old documents as the new one (spec 055 §10)."""
    if not isinstance(llm, dict):
        raise MigrationError("llm.yaml: ожидается словарь")
    chat = chat or {}
    result = Migration(data={})
    providers = _providers(llm, chat)
    result.data["providers"] = providers
    provider_ids = {str(p.get("id")) for p in providers}

    commands: list[dict[str, Any]] = []
    taken: set[str] = set()
    for old in chat.get("commands") or []:
        if not isinstance(old, dict) or not old.get("id"):
            continue
        command, _ = _chat_command(old, llm)
        command["id"] = _unique(str(command["id"]), taken)
        commands.append(command)

    chat_ids = {str(c["id"]) for c in commands}
    defaults: dict[str, Any] = {}
    for kind in FEATURE_KINDS:
        presets = _presets(llm, kind)
        chosen = _chosen_preset(llm, kind, None)
        chosen_id = str(chosen.get("id")) if chosen and chosen.get("id") else None
        generated_default: str | None = None
        # The chat command of this kind already carries the default preset's settings.
        chat_command = next(
            (c for c in commands if c["kind"] == kind and c["id"] in chat_ids),
            None,
        )
        if chat_command is not None:
            defaults[kind] = chat_command["id"]
        for preset in presets:
            preset_id = str(preset.get("id") or "")
            if not preset_id:
                continue
            if chat_command is not None and preset_id == chosen_id:
                continue  # its settings live in the chat command
            slug = _slug(preset_id)
            base = slug if slug.startswith(f"{kind}-") else f"{kind}-{slug}"
            command_id = _unique(base, taken)
            command = _command_from_preset(kind, preset, command_id)
            commands.append(command)
            if preset_id == chosen_id:
                generated_default = command_id
        if chat_command is None:
            if generated_default is not None:
                defaults[kind] = generated_default
            elif presets:
                # A preset with an unusable id: still have a default if a command exists.
                first = next((c for c in commands if c["kind"] == kind), None)
                if first is not None:
                    defaults[kind] = str(first["id"])
    # `defaults.chat` keeps the old chat's model choice.
    chat_preset = (chat.get("default_preset") or llm.get("default_preset")) or None
    provider, model = _general_target(llm, str(chat_preset) if chat_preset else None)
    if provider and model:
        if provider not in provider_ids:
            result.warnings.append(
                f"defaults.chat: провайдера {provider!r} нет в providers; умолчание не задано"
            )
        else:
            defaults["chat"] = {"provider": provider, "model": model}
    result.data["commands"] = commands
    if defaults:
        result.data["defaults"] = defaults
    result.data["limits"] = copy.deepcopy(
        chat.get("limits")
        or {
            "history_chars": 60000,
            "vacancy_chars": 12000,
            "resume_chars": 30000,
            "draft_chars": 20000,
        }
    )
    if not commands:
        result.warnings.append("команд нет: чат останется без команд, фичи недоступны")
    try:
        parse_config(result.data)
    except Exception as exc:  # the conversion must not write a config the app rejects
        raise MigrationError(f"после миграции конфиг невалиден: {exc}") from exc
    return result


def _backup(path: Path) -> Path:
    target = path.with_suffix(path.suffix + ".bak")
    index = 2
    while target.exists():
        target = path.with_suffix(path.suffix + f".bak.{index}")
        index += 1
    target.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    return target


def _load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = make_yaml().load(path.read_text(encoding="utf-8"))
    except YAMLError as exc:
        raise MigrationError(f"{path}: невалидный YAML: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise MigrationError(f"{path}: ожидается словарь")
    return to_plain(data)


def apply(
    llm_path: Path, chat_path: Path, *, dry_run: bool = False
) -> tuple[Migration, list[Path]]:
    """Read the old files, convert and write; returns the result and the backups made."""
    llm = _load(llm_path)
    chat = _load(chat_path)
    if not llm and not chat:
        raise MigrationError(f"нет конфигов: {llm_path} и {chat_path}")
    result = convert(llm, chat)
    if dry_run:
        return result, []
    buf = io.StringIO()
    make_yaml().dump(result.data, buf)
    text = HEADER + buf.getvalue()
    backups: list[Path] = []
    if llm_path.exists():
        backups.append(_backup(llm_path))
    llm_path.write_text(text, encoding="utf-8")
    if chat_path.exists():
        backups.append(_backup(chat_path))
        chat_path.unlink()
    return result, backups
