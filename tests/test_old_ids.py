"""Vacancies older than max_age remembered in the cursor (spec 003 §2)."""

from datetime import UTC, datetime, timedelta

from vacancy_aggregator.connectors.base import OLD_IDS_KEPT, OldIds

NOW = datetime(2026, 11, 14, 12, tzinfo=UTC)
WEEK_AGO = NOW - timedelta(days=7)


def test_old_id_is_skipped_while_older_than_since() -> None:
    old = OldIds(None, since=WEEK_AGO)
    old.add("1", NOW - timedelta(days=10))
    assert "1" in old
    assert "2" not in old


def test_longer_max_age_brings_old_ids_back() -> None:
    old = OldIds(None, since=WEEK_AGO)
    old.add("1", NOW - timedelta(days=10))
    old.add("2", NOW - timedelta(days=40))
    cursor = {"old": old.dump()}

    longer = OldIds(cursor, since=NOW - timedelta(days=30))
    assert "1" not in longer  # now within max_age: opened again
    assert "2" in longer
    assert longer.dump() == [["2", (NOW - timedelta(days=40)).isoformat()]]


def test_bare_ids_from_old_cursors_are_opened_again() -> None:
    old = OldIds({"old": ["1", ["2", "not a date"]]}, since=WEEK_AGO)
    assert "1" not in old
    assert "2" not in old
    assert old.dump() == []


def test_dump_keeps_the_newest_entries() -> None:
    old = OldIds(None, since=WEEK_AGO)
    for i in range(OLD_IDS_KEPT + 5):
        old.add(str(i), NOW - timedelta(days=10))
    old.add("0", NOW - timedelta(days=11))  # seen again: moves to the end
    kept = [vid for vid, _ in old.dump()]
    assert len(kept) == OLD_IDS_KEPT
    assert kept[-1] == "0"
    assert "5" not in kept
    assert "6" in kept


def test_round_trip_through_cursor() -> None:
    old = OldIds(None, since=WEEK_AGO)
    old.add("1", NOW - timedelta(days=10))
    again = OldIds({"old": old.dump()}, since=WEEK_AGO)
    assert "1" in again
