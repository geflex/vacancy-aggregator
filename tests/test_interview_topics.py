"""Spec 026 §3, §4.1: topics, difficulty, order of questions, memory between sessions, the
resume's experience in the prompt — pure functions."""

from datetime import UTC, datetime, timedelta

from test_cv import PROFILE, REGISTRY, TODAY

from vacancy_aggregator.cv.match import profile_experience
from vacancy_aggregator.interview.profile import experience_text, years_line
from vacancy_aggregator.interview.topics import (
    Answered,
    Asked,
    Planned,
    Topic,
    TopicStat,
    difficulty,
    next_difficulty,
    pick,
    plan_review,
    plan_vacancy,
    start_difficulty,
    topic_stat,
    unlearned,
    vacancy_topics,
)

NOW = datetime(2026, 11, 12, 12, tzinfo=UTC)
INTERVALS = [1, 3, 7, 14, 30]


def _stat(
    topic: str, avg: float, answers: int = 4, due: timedelta = timedelta(days=3)
) -> TopicStat:
    return TopicStat(topic, answers, 0, avg, 3, 1, NOW + due)


def test_vacancy_topics() -> None:
    skills = [
        {"name": "postgres", "min_years": 3},  # a synonym → the canonical name
        {"name": "Redis", "optional": True},
        "Redis",  # required too: required wins
        {"name": "Английский язык"},  # not a skill
        {"name": "Unknown  Thing", "optional": True},
        {"name": "PostgreSQL"},  # a repeat
        {"name": "  "},
        42,
    ]
    assert vacancy_topics(skills, REGISTRY) == [
        Topic("PostgreSQL", 1.0),
        Topic("Redis", 1.0),
        Topic("Unknown Thing", 0.5),
    ]
    assert vacancy_topics(None, REGISTRY) == []


def test_start_difficulty() -> None:
    mine = {"postgresql": 4.0, "kafka": 0.5, "go": None}
    assert start_difficulty("senior", mine, "PostgreSQL", None) == 4
    assert start_difficulty(None, mine, "PostgreSQL", None) == 3  # no seniority — the middle
    assert start_difficulty("senior", mine, "Kafka", None) == 3  # under a year
    assert start_difficulty("senior", mine, "Rust", None) == 3  # not in the resume
    assert start_difficulty("senior", mine, "Go", None) == 4  # a core skill without years
    assert start_difficulty("senior", mine, "PostgreSQL", _stat("PostgreSQL", 1.0)) == 3  # weak
    assert start_difficulty("junior", mine, "Rust", _stat("Rust", 0.0)) == 1  # clamped
    assert start_difficulty("intern", {}, "Rust", _stat("Rust", 0.0)) == 1
    # One answer is not enough to call a topic weak.
    assert start_difficulty("senior", mine, "PostgreSQL", _stat("PostgreSQL", 0.0, answers=1)) == 4


def test_ladder() -> None:
    assert [next_difficulty(3, s) for s in range(5)] == [2, 2, 3, 4, 4]
    assert next_difficulty(5, 4) == 5 and next_difficulty(1, 0) == 1


def test_plan_vacancy_order() -> None:
    topics = [Topic("A", 1.0), Topic("B", 0.5), Topic("C", 1.0), Topic("D", 1.0)]
    stats = {
        "b": _stat("B", 0.0, due=-timedelta(days=1)),  # overdue: first despite the weight
        "c": _stat("C", 2.0),  # weakness 0.5 → priority 1.5, ahead of A and D
    }
    plan = plan_vacancy(topics, "middle", {"a": 2.0, "c": 2.0, "d": 2.0}, stats, NOW)
    assert [p.topic for p in plan] == ["B", "C", "A", "D"]
    assert plan[0].due and not plan[1].due
    assert plan[0].difficulty == 1  # middle 3, no experience −1, weak −1


def test_pick_and_difficulty() -> None:
    plan = [Planned("A", 1.0, 3), Planned("B", 1.0, 2), Planned("C", 1.0, 4)]
    asked: list[Asked] = []
    order = []
    scores = {"A": [4, 4], "B": [0, 1, 0], "C": [2, 3, 1]}
    for _ in range(8):
        p = pick(plan, asked, questions=8, per_topic=3)
        if p is None:
            break
        order.append(p.topic)
        score = scores[p.topic][sum(a.topic == p.topic for a in asked)]
        asked.append(Asked(p.topic, difficulty(p, asked), score))
    # Each once, then the worst of the session, capped at 3 a topic.
    assert order == ["A", "B", "C", "B", "B", "C", "C", "A"]
    assert pick(plan, asked, questions=20, per_topic=2) is None  # no topic has room left
    assert pick(plan, asked[:2], questions=2, per_topic=3) is None  # the session is full
    assert [a.difficulty for a in asked if a.topic == "B"] == [2, 1, 1]
    assert [a.difficulty for a in asked if a.topic == "A"] == [3, 4]
    assert pick([], [], questions=5, per_topic=3) is None


def test_plan_review() -> None:
    stats = [
        TopicStat("A", 3, 0, 3.0, 4, 2, NOW - timedelta(days=1)),
        TopicStat("B", 3, 0, 1.0, 9, 1, NOW - timedelta(days=5)),
        TopicStat("C", 3, 0, 1.0, 2, 1, NOW + timedelta(days=1)),  # not yet
    ]
    plan = plan_review(stats, NOW)
    assert [(p.topic, p.difficulty, p.due) for p in plan] == [("B", 5, True), ("A", 4, True)]


def test_topic_stat_replay() -> None:
    day = timedelta(days=1)
    s1, s2, s3 = NOW - 10 * day, NOW - 5 * day, NOW - day
    answers = [
        Answered(1, s1, 4, 3, False),
        Answered(1, s1, 3, 4, False),  # session 1 mean 3.5: box 1 → 2
        Answered(2, s2, 4, 4, False),  # session 2: box 3
        Answered(3, s3, 0, 5, True),
        Answered(3, s3, 1, 4, False),  # session 3 mean 0.5: back to box 1
    ]
    stat = topic_stat("PostgreSQL", answers, INTERVALS, window=3)
    assert stat is not None
    # The last answer: difficulty 4, score 1 — the ladder leaves the topic at 3.
    assert (stat.answers, stat.dont_know, stat.box, stat.last_difficulty) == (5, 1, 1, 3)
    assert stat.avg_score == (4 + 0 + 1) / 3  # the last 3
    assert stat.due_at == s3 + day
    good = topic_stat("X", answers[:3], INTERVALS, window=10)
    assert good is not None and good.box == 3 and good.due_at == s2 + 7 * day
    # A middle score keeps the box; the top box stays the top.
    mid = topic_stat("X", [Answered(1, s1, 2, 3, False)], INTERVALS, window=10)
    assert mid is not None and mid.box == 1
    many = [Answered(i, NOW + i * day, 4, 3, False) for i in range(8)]
    top = topic_stat("X", many, INTERVALS, window=10)
    assert top is not None and top.box == 5 and top.due_at == many[-1].session_end + 30 * day
    assert topic_stat("X", [], INTERVALS, window=10) is None


def test_weak_and_unlearned() -> None:
    assert _stat("A", 2.0).weak and not _stat("A", 2.5).weak
    assert unlearned(3, 2) and not unlearned(4, 2)


def test_experience_text() -> None:
    mine = profile_experience(PROFILE, REGISTRY, TODAY)
    assert years_line("Rust", mine) == "Rust: нет опыта по резюме"
    assert experience_text("none", "Redis", PROFILE, REGISTRY, TODAY, 3000) is None
    years = experience_text("years", "PostgreSQL", PROFILE, REGISTRY, TODAY, 3000)
    assert years is not None and years.startswith("PostgreSQL: 5,") and "\n" not in years
    full = experience_text("full", "redis", PROFILE, REGISTRY, TODAY, 3000)
    assert full is not None
    lines = full.splitlines()
    assert lines[0].startswith("redis: 2,")
    assert lines[1].startswith("- Acme, 2024-04 — н. в., ")
    assert "Senior Python-разработчик" in lines[1]
    assert lines[2] == "  - Внедрил кэш"  # only the achievement with the skill
    assert "OldCo" not in full  # Redis is not in its stack
    assert "@ivan" not in full and "Иван" not in full  # no contacts, no name
    pg = experience_text("full", "PostgreSQL", PROFILE, REGISTRY, TODAY, 3000)
    assert pg is not None and "Acme" in pg and "OldCo" in pg
    short = experience_text("full", "PostgreSQL", PROFILE, REGISTRY, TODAY, 40)
    assert short is not None and len(short) <= 40 and short.endswith("…")
    # No experience — nothing but the line, even in `full`.
    assert experience_text("full", "Rust", PROFILE, REGISTRY, TODAY, 3000) == years_line(
        "Rust", mine
    )
