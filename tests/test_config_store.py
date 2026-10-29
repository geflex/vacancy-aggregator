from pathlib import Path

import pytest

from vacancy_aggregator.config import ConfigError
from vacancy_aggregator.config.store import ConfigStore, to_plain

ORIGINAL = """\
# Top comment
keywords:   # what to search
  - python
  - "data engineer"
# comment after the list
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
    assert settings.keywords == ["python", "data engineer", "django"]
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


def test_saving_unchanged_document_keeps_file_identical(store: ConfigStore) -> None:
    store.save_document(to_plain(store.load().document))
    assert store.raw() == ORIGINAL


def test_shrinking_a_list_keeps_the_following_comment(store: ConfigStore) -> None:
    data = to_plain(store.load().document)
    data["keywords"] = ["python"]
    store.save_document(data)
    assert "# comment after the list" in store.raw()


def test_reorder_sources_keeps_comments_and_ignores_unknown_ids(store: ConfigStore) -> None:
    store.reorder_sources(["manual", "tg", "hh"])
    assert [s.id for s in store.settings.sources] == ["tg", "hh"]
    text = store.raw()
    assert "# Moscow, SPb" in text and "# web" in text and "# Top comment" in text
    store.reorder_sources(["hh"])  # a partial list: the others keep their places
    assert [s.id for s in store.settings.sources] == ["tg", "hh"]
    with pytest.raises(ConfigError, match="повтор"):
        store.reorder_sources(["hh", "hh"])
