"""Moving inline prompts from `llm.yaml`/`chat.yaml` into `config/prompts.yaml` (spec 050 §8.2).

One-off help for the upgrade: the app itself does not rewrite the configs. The round-trip
documents are edited in place, so comments survive; every changed file gets a timestamped backup.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError

from vacancy_aggregator.config.loader import make_yaml
from vacancy_aggregator.config.store import dump, to_plain, write_atomic
from vacancy_aggregator.prompts.model import Prompt, PromptConfigError, parse_prompts

STEP_PRESETS = ("analyst_presets", "interview_presets", "tailor_presets", "metadata_presets")


class MigrationError(Exception):
    pass


@dataclass
class Plan:
    added: list[Prompt] = field(default_factory=list)
    changed_llm: bool = False
    changed_chat: bool = False
    changed_prompts: bool = False
    llm_text: str | None = None
    chat_text: str | None = None
    prompts_text: str | None = None
    backups: list[Path] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.changed_llm or self.changed_chat or self.changed_prompts)


def _load(path: Path) -> CommentedMap | None:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        doc = make_yaml().load(text)
    except YAMLError as exc:
        raise MigrationError(f"{path}: невалидный YAML: {exc}") from exc
    if doc is None:
        return CommentedMap()
    if not isinstance(doc, CommentedMap):
        raise MigrationError(f"{path}: ожидается словарь")
    return doc


def _existing(doc: CommentedMap | None, path: Path) -> list[Prompt]:
    if doc is None:
        return []
    try:
        return list(parse_prompts(to_plain(doc)).prompts)
    except PromptConfigError as exc:
        raise MigrationError(f"{path}: {', '.join(exc.errors)}") from exc


def _add(known: dict[str, str], added: list[Prompt], prompt_id: str, name: str, text: str) -> str:
    """The id to reference: an existing prompt with the same text or a new one."""
    text = text.strip("\n")
    if prompt_id in known:
        if known[prompt_id] == text:
            return prompt_id
        raise MigrationError(f"промпт {prompt_id!r} уже есть с другим текстом")
    known[prompt_id] = text
    added.append(Prompt(id=prompt_id, name=name, text=text))
    return prompt_id


def _chat_prompt_id(known: dict[str, str], prompt_id: str, text: str) -> str:
    if prompt_id not in known or known[prompt_id] == text.strip("\n"):
        return prompt_id
    prefixed = f"chat.{prompt_id}"
    if prefixed in known and known[prefixed] != text.strip("\n"):
        raise MigrationError(f"промпт {prefixed!r} уже есть с другим текстом")
    return prefixed


def plan(
    llm_path: Path,
    chat_path: Path,
    prompts_path: Path,
    *,
    llm_text: str | None = None,
    chat_text: str | None = None,
) -> Plan:
    """What would change; no files are touched."""
    llm = _load(llm_path) if llm_text is None else _load_text(llm_path, llm_text)
    chat = _load(chat_path) if chat_text is None else _load_text(chat_path, chat_text)
    prompts_doc = _load(prompts_path)
    existing = _existing(prompts_doc, prompts_path)
    known = {p.id: p.text.strip("\n") for p in existing}
    result = Plan()
    added = result.added

    if llm is not None:
        presets = llm.get("presets")
        if isinstance(presets, CommentedSeq):
            for preset in presets:
                if not isinstance(preset, CommentedMap) or "system_prompt" not in preset:
                    continue
                text = str(preset.pop("system_prompt") or "").strip()
                result.changed_llm = True
                if text:
                    preset_id = str(preset.get("id") or "preset")
                    prompt_id = _add(
                        known,
                        added,
                        f"preset.{preset_id}",
                        str(preset.get("name") or preset_id),
                        text,
                    )
                    preset["prompt"] = prompt_id
        for field_name in STEP_PRESETS:
            presets = llm.get(field_name)
            if not isinstance(presets, CommentedSeq):
                continue
            for preset in presets:
                if not isinstance(preset, CommentedMap):
                    continue
                refs = preset.get("prompts")
                if not isinstance(refs, CommentedMap):
                    continue
                for step in list(refs.keys()):
                    text = str(refs.get(step) or "").strip()
                    # Already a reference: the second run must not move the text again.
                    if text in known or text.startswith("builtin."):
                        continue
                    result.changed_llm = True
                    if text:
                        preset_id = str(preset.get("id") or "preset")
                        title = str(preset.get("name") or preset_id)
                        refs[step] = _add(
                            known, added, f"{preset_id}.{step}", f"{title}: {step}", text
                        )
                    else:
                        del refs[step]
                if not refs:
                    preset.pop("prompts")
        if result.changed_llm:
            result.llm_text = dump(llm)

    if chat is not None:
        given = chat.get("prompts")
        if isinstance(given, CommentedSeq):
            result.changed_chat = True
            for item in given:
                if not isinstance(item, CommentedMap):
                    continue
                prompt_id = str(item.get("id") or "")
                text = str(item.get("text") or "").strip()
                if not prompt_id or not text:
                    raise MigrationError("chat.yaml: у промпта нет id или текста")
                target = _chat_prompt_id(known, prompt_id, text)
                _add(known, added, target, str(item.get("name") or target), text)
            del chat["prompts"]
            result.chat_text = dump(chat)

    if added:
        result.changed_prompts = True
        doc = prompts_doc or CommentedMap()
        seq = doc.get("prompts")
        if not isinstance(seq, CommentedSeq):
            seq = CommentedSeq()
            doc["prompts"] = seq
        for prompt in added:
            seq.append(
                CommentedMap(
                    {
                        "id": prompt.id,
                        **({"name": prompt.name} if prompt.name else {}),
                        "text": prompt.text,
                    }
                )
            )
        try:
            parse_prompts(to_plain(doc))
        except PromptConfigError as exc:
            raise MigrationError("; ".join(exc.errors)) from exc
        result.prompts_text = dump(doc)
    return result


def _load_text(path: Path, text: str) -> CommentedMap | None:
    try:
        doc = make_yaml().load(text)
    except YAMLError as exc:
        raise MigrationError(f"{path}: невалидный YAML: {exc}") from exc
    if doc is None:
        return None
    if not isinstance(doc, CommentedMap):
        raise MigrationError(f"{path}: ожидается словарь")
    return doc


def apply(
    llm_path: Path,
    chat_path: Path,
    prompts_path: Path,
    *,
    dry_run: bool = False,
) -> Plan:
    """Plan and, unless `dry_run`, write the changed files with timestamped backups."""
    result = plan(llm_path, chat_path, prompts_path)
    if dry_run or result.empty:
        return result
    stamp = time.strftime("%Y%m%dT%H%M%S")
    writes: list[tuple[Path, str]] = []
    if result.llm_text is not None:
        writes.append((llm_path, result.llm_text))
    if result.chat_text is not None:
        writes.append((chat_path, result.chat_text))
    if result.prompts_text is not None:
        writes.append((prompts_path, result.prompts_text))
    for path, text in writes:
        if path.exists():
            backup = path.with_name(f"{path.name}.bak-{stamp}")
            backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
            result.backups.append(backup)
        write_atomic(path, text)
    return result


def summary(result: Plan) -> str:
    lines: list[str] = []
    if result.added:
        lines.append(f"перенесено промптов: {len(result.added)}")
        lines.extend(f"  {p.id} — {p.title}" for p in result.added)
    for name, changed in (
        ("llm.yaml", result.changed_llm),
        ("chat.yaml", result.changed_chat),
        ("prompts.yaml", result.changed_prompts),
    ):
        if changed:
            lines.append(f"{name}: изменения")
    return "\n".join(lines) if lines else "менять нечего"
