"""API keys of LLM providers (spec 015 §3): `VA_DATA_DIR/secrets.yaml`, mode 0600.

A key entered in the UI wins; the provider's `api_key_env` variable is the fallback. The full key
leaves this module only towards the provider: the API shows whether it is set and its last 4.
"""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from ruamel.yaml.comments import CommentedMap

from vacancy_aggregator.config.env import get_env
from vacancy_aggregator.config.loader import make_yaml
from vacancy_aggregator.config.store import dump, to_plain, write_atomic
from vacancy_aggregator.llm.config import Provider

type KeySource = Literal["settings", "env"]


@dataclass(frozen=True)
class KeyStatus:
    set: bool
    last4: str | None = None
    source: KeySource | None = None


class SecretStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def _keys(self) -> dict[str, str]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        data = to_plain(make_yaml().load(text)) or {}
        keys = data.get("api_keys") if isinstance(data, dict) else None
        if not isinstance(keys, dict):
            return {}
        return {str(k): str(v) for k, v in keys.items() if v}

    def _write(self, keys: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            doc = make_yaml().load(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            doc = None
        if not isinstance(doc, CommentedMap):
            doc = CommentedMap()
        doc["api_keys"] = CommentedMap(sorted(keys.items()))
        write_atomic(self.path, dump(doc), mode=0o600)

    def set(self, provider_id: str, value: str) -> None:
        value = value.strip()
        if not value:
            raise ValueError("пустой ключ")
        keys = self._keys()
        keys[provider_id] = value
        self._write(keys)

    def delete(self, provider_id: str) -> None:
        keys = self._keys()
        if keys.pop(provider_id, None) is not None:
            self._write(keys)

    def resolve(self, provider: Provider) -> tuple[str, KeySource] | None:
        if key := self._keys().get(provider.id):
            return key, "settings"
        if provider.api_key_env and (key := os.environ.get(provider.api_key_env, "").strip()):
            return key, "env"
        return None

    def status(self, provider: Provider) -> KeyStatus:
        found = self.resolve(provider)
        if found is None:
            return KeyStatus(set=False)
        key, source = found
        return KeyStatus(set=True, last4=key[-4:] if len(key) >= 8 else None, source=source)


@lru_cache
def get_secret_store() -> SecretStore:
    return SecretStore(get_env().secrets_path)
