"""Topics, difficulty, order of questions and the memory between sessions (spec 026 §3). Pure.

The code decides what to ask and how hard; the LLM only words the question and grades the answer.
A topic is a skill of the registry by its canonical name; its statistics are recomputed from the
answers of finished sessions, so deleting a session recomputes its topics.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from vacancy_aggregator.cv.match import OPTIONAL, REQUIRED, Experience
from vacancy_aggregator.skills.registry import NOT_SKILL, Registry, key

MIN_DIFFICULTY, MAX_DIFFICULTY = 1, 5
MAX_SCORE = 4
# Difficulty by the vacancy's seniority; unknown — the middle (§3.2).
SENIORITY_DIFFICULTY = {"intern": 2, "junior": 2, "middle": 3, "senior": 4, "lead": 4}
DEFAULT_DIFFICULTY = 3
WEAK_FROM = 0.5  # weakness from which a topic is weak…
WEAK_MIN_ANSWERS = 2  # …with at least this many answers


def clamp(difficulty: int) -> int:
    return max(MIN_DIFFICULTY, min(MAX_DIFFICULTY, difficulty))


@dataclass(frozen=True)
class Topic:
    """A topic of a vacancy: a skill with its weight (1 required, 0.5 optional, 011 §6.2)."""

    topic: str
    weight: float


def vacancy_topics(skills: Any, registry: Registry) -> list[Topic]:
    """The vacancy's `skills` metadata as topics: canonical names, no «not a skill», no repeats
    (a skill both required and optional is required)."""
    out: dict[str, Topic] = {}
    for item in skills if isinstance(skills, list) else []:
        raw = item.get("name") if isinstance(item, dict) else item
        if not isinstance(raw, str) or not raw.strip():
            continue
        canonical = registry.canonical(raw)
        if canonical == NOT_SKILL:
            continue
        name = canonical or " ".join(raw.split())
        weight = OPTIONAL if isinstance(item, dict) and item.get("optional") else REQUIRED
        k = key(name)
        if k not in out or out[k].weight < weight:
            out[k] = Topic(name, weight)
    return list(out.values())


@dataclass(frozen=True)
class TopicStat:
    """What finished sessions say about a topic (§3.4)."""

    topic: str
    answers: int
    dont_know: int
    avg_score: float  # over the last `window` answers
    last_difficulty: int
    box: int  # Leitner, 1…len(intervals)
    due_at: datetime

    @property
    def weakness(self) -> float:
        """0 — strong, 1 — weak."""
        return 1 - self.avg_score / MAX_SCORE

    @property
    def weak(self) -> bool:
        return self.answers >= WEAK_MIN_ANSWERS and self.weakness >= WEAK_FROM


def start_difficulty(
    seniority: str | None, mine: Experience, topic: str, stat: TopicStat | None
) -> int:
    """By the vacancy's seniority, less for a skill I lack or have under a year, less for a weak
    topic (§3.2). A skill without years (a core one, 018 §3.6) is not a lack."""
    difficulty = SENIORITY_DIFFICULTY.get(seniority or "", DEFAULT_DIFFICULTY)
    k = key(topic)
    years = mine.get(k)  # None or 0 — without years
    if k not in mine or (years and years < 1):
        difficulty -= 1
    if stat is not None and stat.weak:
        difficulty -= 1
    return clamp(difficulty)


def next_difficulty(current: int, score: int) -> int:
    """The ladder: ≥3 — harder, ≤1 — easier, 2 — the same."""
    if score >= 3:
        return clamp(current + 1)
    if score <= 1:
        return clamp(current - 1)
    return current


@dataclass(frozen=True)
class Planned:
    """A topic of a session with its weight and start difficulty, in the order of priority."""

    topic: str
    weight: float
    difficulty: int
    due: bool = False  # its review is due

    def as_dict(self) -> dict[str, Any]:
        return {
            "topic": self.topic,
            "weight": self.weight,
            "difficulty": self.difficulty,
            "due": self.due,
        }

    @classmethod
    def of(cls, data: dict[str, Any]) -> "Planned":
        return cls(data["topic"], data["weight"], data["difficulty"], data.get("due", False))


def plan_vacancy(
    topics: Sequence[Topic],
    seniority: str | None,
    mine: Experience,
    stats: dict[str, TopicStat],  # by skill key
    now: datetime,
) -> list[Planned]:
    """Due topics first, then by weight × (1 + weakness) (§3.3 p.1); stable otherwise."""
    planned = []
    for t in topics:
        stat = stats.get(key(t.topic))
        planned.append(
            (
                Planned(
                    t.topic,
                    t.weight,
                    start_difficulty(seniority, mine, t.topic, stat),
                    due=stat is not None and stat.due_at <= now,
                ),
                t.weight * (1 + (stat.weakness if stat else 0)),
            )
        )
    planned.sort(key=lambda p: (not p[0].due, -p[1]))
    return [p for p, _ in planned]


def plan_review(stats: Iterable[TopicStat], now: datetime) -> list[Planned]:
    """Topics whose review is due, the most overdue first; at their last difficulty (§3.3)."""
    due = sorted((s for s in stats if s.due_at <= now), key=lambda s: s.due_at)
    return [Planned(s.topic, REQUIRED, clamp(s.last_difficulty), due=True) for s in due]


@dataclass(frozen=True)
class Asked:
    """A question of the session: its topic, difficulty and score (None — not graded yet)."""

    topic: str
    difficulty: int
    score: int | None


def _mean(values: Sequence[int]) -> float:
    return sum(values) / len(values) if values else 0.0


def pick(
    plan: Sequence[Planned], asked: Sequence[Asked], questions: int, per_topic: int
) -> Planned | None:
    """The topic of the next question, None — the session is over (§3.3): every topic once in
    the plan's order, then the worst of the session, at most `per_topic` questions a topic."""
    if len(asked) >= questions or not plan:
        return None
    counts: dict[str, int] = {}
    scores: dict[str, list[int]] = {}
    for a in asked:
        counts[a.topic] = counts.get(a.topic, 0) + 1
        if a.score is not None:
            scores.setdefault(a.topic, []).append(a.score)
    for p in plan:
        if not counts.get(p.topic):
            return p
    left = [p for p in plan if counts[p.topic] < per_topic]
    if not left:
        return None
    order = {p.topic: i for i, p in enumerate(plan)}
    return min(left, key=lambda p: (_mean(scores.get(p.topic, [])), order[p.topic]))


def difficulty(planned: Planned, asked: Sequence[Asked]) -> int:
    """The topic's difficulty now: the start one, moved by the ladder after each graded answer."""
    current = planned.difficulty
    for a in asked:
        if a.topic == planned.topic and a.score is not None:
            current = next_difficulty(a.difficulty, a.score)
    return current


@dataclass(frozen=True)
class Answered:
    """A graded answer of a finished session, for the statistics."""

    session_id: int
    session_end: datetime
    score: int
    difficulty: int
    dont_know: bool


def topic_stat(
    topic: str, answers: Sequence[Answered], intervals: Sequence[int], window: int
) -> TopicStat | None:
    """Replay of the topic's answers (§3.4): the mean of the last `window`; Leitner box by each
    session's mean (≥3 up, ≤1 to the first, else stays), review = last session + interval."""
    if not answers:
        return None
    ordered = sorted(answers, key=lambda a: a.session_end)
    sessions: dict[int, list[Answered]] = {}
    for a in ordered:
        sessions.setdefault(a.session_id, []).append(a)
    box = 1
    end = ordered[-1].session_end
    for items in sessions.values():
        mean = _mean([a.score for a in items])
        if mean >= 3:
            box = min(box + 1, len(intervals))
        elif mean <= 1:
            box = 1
        end = items[-1].session_end
    last = ordered[-window:]
    return TopicStat(
        topic=topic,
        answers=len(ordered),
        dont_know=sum(a.dont_know for a in ordered),
        avg_score=_mean([a.score for a in last]),
        # where the ladder left the topic: a review starts there (§3.3)
        last_difficulty=next_difficulty(ordered[-1].difficulty, ordered[-1].score),
        box=box,
        due_at=end + timedelta(days=intervals[box - 1]),
    )


def unlearned(answers: int, dont_know: int) -> bool:
    """More than half «don't know»: to learn, not to repeat (§3.4)."""
    return dont_know * 2 > answers
