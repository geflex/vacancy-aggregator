"""`config/llm.yaml`: loading by mtime and edits from the UI (spec 015 §2, §6; plan §1).

Like `skills.yaml`: a file with errors does not replace the config in use (the last valid one
stays, the errors are reported); edits go into the round-trip document, so comments survive.
"""

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError

from vacancy_aggregator.config.env import get_env
from vacancy_aggregator.config.loader import make_yaml
from vacancy_aggregator.config.store import (
    StaleConfigError,
    dump,
    merge_into,
    to_plain,
    write_atomic,
)
from vacancy_aggregator.llm.config import (
    LlmConfig,
    LlmConfigError,
    Preset,
    StepPreset,
    parse_config,
    validate_prompts,
)
from vacancy_aggregator.prompts import get_library


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    """Drop empty optional keys, so the file stays short."""
    return {k: v for k, v in data.items() if v not in (None, "", {}, [])}


def preset_data(preset: Preset) -> dict[str, Any]:
    data = _clean(preset.model_dump())
    data.setdefault("model", preset.model)
    return data


def config_data(config: LlmConfig) -> dict[str, Any]:
    data: dict[str, Any] = {
        "providers": [
            {
                **_clean(p.model_dump(exclude={"pdf_input"})),
                **({"pdf_input": True} if p.pdf_input else {}),
            }
            for p in config.providers
        ],
        "presets": [preset_data(p) for p in config.presets],
    }
    if config.default_preset:
        data["default_preset"] = config.default_preset
    if config.analyst_presets:
        data["analyst_presets"] = [step_preset_data(p) for p in config.analyst_presets]
    if config.default_analyst_preset:
        data["default_analyst_preset"] = config.default_analyst_preset
    if config.interview_presets:
        data["interview_presets"] = [step_preset_data(p) for p in config.interview_presets]
    if config.default_interview_preset:
        data["default_interview_preset"] = config.default_interview_preset
    if config.tailor_presets:
        data["tailor_presets"] = [step_preset_data(p) for p in config.tailor_presets]
    if config.default_tailor_preset:
        data["default_tailor_preset"] = config.default_tailor_preset
    if config.metadata_presets:
        data["metadata_presets"] = [step_preset_data(p) for p in config.metadata_presets]
    if config.default_metadata_preset:
        data["default_metadata_preset"] = config.default_metadata_preset
    return data


def step_preset_data(preset: StepPreset) -> dict[str, Any]:
    data = _clean(preset.model_dump(exclude={"prompts"}))
    data.setdefault("model", preset.model)
    if prompts := {k: v for k, v in preset.prompts.items() if v.strip()}:
        data["prompts"] = prompts
    return data


class PresetNotFound(KeyError):
    pass


class LlmStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._stamp: tuple[int, int, int] | None = None
        self._config = LlmConfig()
        self._errors: list[str] = []

    def _read(self) -> str | None:
        try:
            return self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def _parse(self, text: str | None) -> tuple[CommentedMap | None, LlmConfig]:
        if text is None:
            return None, LlmConfig()
        try:
            doc = make_yaml().load(text)
        except YAMLError as exc:
            raise LlmConfigError([f"невалидный YAML: {exc}"]) from exc
        if doc is not None and not isinstance(doc, CommentedMap):
            raise LlmConfigError(["ожидается словарь с providers и presets"])
        config = parse_config(to_plain(doc))
        if errors := validate_prompts(config, get_library()):
            raise LlmConfigError(errors)
        return doc, config

    def load(self) -> LlmConfig:
        """The config in use; re-read when the file changes."""
        try:
            st = self.path.stat()
            stamp: tuple[int, int, int] | None = (st.st_mtime_ns, st.st_size, st.st_ino)
        except FileNotFoundError:
            stamp = None
        if stamp != self._stamp or stamp is None:
            self._stamp = stamp
            try:
                _, self._config = self._parse(self._read())
                self._errors = []
            except LlmConfigError as exc:
                self._errors = exc.errors  # the previous config stays
        return self._config

    @property
    def config(self) -> LlmConfig:
        return self.load()

    @property
    def errors(self) -> list[str]:
        self.load()
        return self._errors

    def version(self) -> str:
        return hashlib.sha256((self._read() or "").encode()).hexdigest()[:16]

    def check_version(self, expected: str | None) -> None:
        if expected is not None and expected != self.version():
            raise StaleConfigError(self.path)

    def raw(self) -> str:
        return self._read() or ""

    def save_raw(self, text: str) -> LlmConfig:
        """The whole file from the settings' YAML tab: checked as on load, saved as typed."""
        _, config = self._parse(text)  # raises: the file stays as it was
        write_atomic(self.path, text)
        self._stamp, self._config, self._errors = None, config, []
        return config

    def _edit(self, change: Any) -> LlmConfig:
        doc, _ = self._parse(self._read())  # the file's own errors refuse the edit
        if doc is None:
            doc = CommentedMap()
        change(doc)
        config = parse_config(to_plain(doc))  # raises: the file stays as it was
        if errors := validate_prompts(config, get_library()):
            raise LlmConfigError(errors)
        write_atomic(self.path, dump(doc))
        self._stamp, self._config, self._errors = None, config, []
        return config

    def save(self, data: dict[str, Any]) -> LlmConfig:
        """The whole document (providers, presets, default_preset) from the settings tab."""
        parse_config(data)  # validate before touching the file
        return self._edit(lambda doc: merge_into(doc, data))

    def upsert_preset(self, preset: Preset, *, create: bool) -> LlmConfig:
        """Save a preset from the cover-letter dialog: a new one, or over an existing one."""
        data = preset_data(preset)

        def change(doc: CommentedMap) -> None:
            seq = doc.get("presets")
            if not isinstance(seq, CommentedSeq):
                seq = doc["presets"] = CommentedSeq()
            index = next(
                (i for i, p in enumerate(seq) if isinstance(p, dict) and p.get("id") == preset.id),
                None,
            )
            if create:
                if index is not None:
                    raise LlmConfigError([f"пресет {preset.id!r} уже есть"])
                seq.append(CommentedMap(data))
            elif index is None:
                raise PresetNotFound(preset.id)
            elif isinstance(seq[index], CommentedMap):
                merge_into(seq[index], data)
            else:
                seq[index] = CommentedMap(data)

        return self._edit(change)


@lru_cache
def get_llm_store() -> LlmStore:
    return LlmStore(get_env().llm_path)
