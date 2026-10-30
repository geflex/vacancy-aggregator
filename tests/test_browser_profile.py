"""Browser profile housekeeping without a browser."""

from pathlib import Path

from vacancy_aggregator.connectors.browser import _clear_singleton


def test_clear_singleton_drops_stale_lock_and_keeps_profile(tmp_path: Path) -> None:
    # What a killed container leaves behind: dangling symlinks naming its host.
    (tmp_path / "SingletonLock").symlink_to("a75cda4ebbc8-160")
    (tmp_path / "SingletonCookie").symlink_to("123456789")
    (tmp_path / "SingletonSocket").symlink_to("/tmp/.org.chromium.Chromium.gone/SingletonSocket")
    (tmp_path / "Default").mkdir()
    (tmp_path / "Local State").write_text("{}")

    _clear_singleton(tmp_path)

    assert sorted(p.name for p in tmp_path.iterdir()) == ["Default", "Local State"]
    _clear_singleton(tmp_path)  # a clean profile is fine too
