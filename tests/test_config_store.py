from pathlib import Path

import pytest

from vacancy_aggregator.config import ConfigError
from vacancy_aggregator.config.store import ConfigStore, to_plain

ORIGINAL = """\
# Top comment
keywords:   # what to search
  - python
  - backend
default_schedule: 2h  # interval

sources:
  # web
  - id: hh
    platform: hh
    params:
      area: [1, 2]  # Moscow, SPb
  - id: tg
    platform: telegram
    url: https://t.me/abcd_jobs
"""


@pytest.fixture
def store(tmp_path: Path) -> ConfigStore:
    path = tmp_path / "settings.yaml"
    path.write_text(ORIGINAL, encoding="utf-8")
    return ConfigStore(path)


def test_save_document_keeps_comments_and_matches_sources_by_id(store: ConfigStore) -> None:
    data = to_plain(store.load().document)
    data["keywords"].append("django")
    data["default_schedule"] = "30m"
    data["sources"].reverse()  # order change
    data["sources"][1]["params"]["area"] = [1]
    data["sources"].append({"id": "rvc", "platform": "rvc"})
    store.save_document(data)

    text = store.raw()
    for comment in ("# Top comment", "# what to search", "# interval", "# Moscow, SPb"):
        assert comment in text
    settings = store.settings
    assert settings.keywords == ["python", "backend", "django"]
    assert settings.default_schedule == "30m"
    assert [s.id for s in settings.sources] == ["tg", "hh", "rvc"]
    assert settings.source("hh").params.model_dump()["area"] == [1]


def test_removed_keys_and_sources_are_removed(store: ConfigStore) -> None:
    data = to_plain(store.load().document)
    del data["default_schedule"]
    data["sources"] = [s for s in data["sources"] if s["id"] != "tg"]
    store.save_document(data)
    assert "default_schedule" not in store.raw()
    assert [s.id for s in store.settings.sources] == ["hh"]


def test_invalid_document_is_not_written(store: ConfigStore) -> None:
    data = to_plain(store.load().document)
    data["default_schedule"] = "sometimes"
    with pytest.raises(ConfigError, match="default_schedule"):
        store.save_document(data)
    assert store.raw() == ORIGINAL


def test_save_raw_validates(store: ConfigStore) -> None:
    with pytest.raises(ConfigError):
        store.save_raw("keywords: []\n")
    assert store.raw() == ORIGINAL
    store.save_raw("keywords: [go]  # new\n")
    assert store.settings.keywords == ["go"]
    assert "# new" in store.raw()
