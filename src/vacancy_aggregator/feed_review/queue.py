"""The decisions queue of the feed review (spec 054 §3–§4).

The screen works with positions, not runs: one card is one `feed_review_items` row of the latest
run that proposed something for the position. The outcome and the kind of a decision are derived
from the item's state and its actions; the same rules are written twice — as pure functions for
the API answers and as SQL expressions for filtering, sorting and facets. The tests keep the two
in step.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, case, func, select, true
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from vacancy_aggregator.cv.match import Experience, Match
from vacancy_aggregator.db.models import (
    ChatThread,
    FeedReviewAction,
    FeedReviewItem,
    FeedReviewRun,
    Vacancy,
    VacancyGroup,
)
from vacancy_aggregator.domain import skill_match

Outcome = Literal["awaiting", "applied", "rejected", "pause", "error", "skipped"]
DecisionKind = Literal["delete", "hide", "high", "medium", "low", "metadata", "note", "none"]
Status = Literal["awaiting", "applied", "rejected", "all"]
Sort = Literal["published", "last_published", "first_seen", "match"]

OUTCOMES: tuple[Outcome, ...] = ("awaiting", "applied", "rejected", "pause", "error", "skipped")
DECISION_KINDS: tuple[DecisionKind, ...] = (
    "delete",
    "hide",
    "high",
    "medium",
    "low",
    "metadata",
    "note",
    "none",
)
PRIORITY_RANK: dict[DecisionKind, int] = {
    "delete": 0,
    "hide": 1,
    "none": 2,
    "low": 3,
    "medium": 4,
    "high": 5,
}
KIND_LABELS: dict[DecisionKind, str] = {
    "delete": "Удалить",
    "hide": "Скрыть",
    "high": "Высокий приоритет",
    "medium": "Средний приоритет",
    "low": "Низкий приоритет",
    "metadata": "Метаданные",
    "note": "Только заметка",
    "none": "Без действий",
}


def _pending(actions: list[FeedReviewAction]) -> list[FeedReviewAction]:
    return [a for a in actions if a.status == "pending"]


def outcome(state: str, actions: list[FeedReviewAction]) -> Outcome:
    """What the card shows (spec 054 §4.1): the state first, then the pending/applied actions."""
    if state == "error":
        return "error"
    if state == "skipped":
        return "skipped"
    if state == "waiting":
        return "pause"
    if any(a.status == "pending" for a in actions):
        return "awaiting"
    if any(a.status == "applied" for a in actions):
        return "applied"
    if any(a.status == "rejected" for a in actions):
        return "rejected"
    return "awaiting"


def _group(actions: list[FeedReviewAction]) -> list[FeedReviewAction]:
    """The actions the decision is made of: pending first, then applied, then rejected."""
    for status in ("pending", "applied", "rejected"):
        group = [a for a in actions if a.status == status]
        if group:
            return group
    return []


def _priority_kind(value: Any) -> DecisionKind:
    return "high" if value == 5 else "medium" if value == 3 else "low"


def decision_kind(state: str, actions: list[FeedReviewAction]) -> DecisionKind:
    """The main proposal of the item (spec 054 §4.1): delete → hide → priority → metadata → note."""
    group = _group(actions)
    if not group:
        return "none"
    kinds = {a.kind for a in group}
    if "delete" in kinds:
        return "delete"
    if "hide" in kinds:
        return "hide"
    if "priority" in kinds:
        latest = max((a for a in group if a.kind == "priority"), key=lambda a: a.id)
        return _priority_kind((latest.payload or {}).get("priority"))
    if "metadata" in kinds:
        return "metadata"
    if kinds & {"note", "note_skipped"}:
        return "note"
    return "none"


# --- SQL expressions: the same rules for WHERE / ORDER BY / facets -----------------------------


def _exists(kind: str | None, status: str) -> ColumnElement[bool]:
    query = select(FeedReviewAction.id).where(
        FeedReviewAction.item_id == FeedReviewItem.id,
        FeedReviewAction.status == status,
    )
    if kind is not None:
        query = query.where(FeedReviewAction.kind == kind)
    return query.exists()


def _has(status: str, *kinds: str) -> ColumnElement[bool]:
    """Whether the item has an action of these kinds in this status group (any kind at all —
    without `kinds`)."""
    condition = FeedReviewAction.status == status
    if kinds:
        condition = condition & FeedReviewAction.kind.in_(kinds)
    return func.bool_or(condition)


def _priority_value(status: str) -> ColumnElement[str]:
    """The value of the group's latest priority action (spec 054 §4.1)."""
    return func.array_agg(
        aggregate_order_by(FeedReviewAction.payload["priority"].astext, FeedReviewAction.id.desc())
    ).filter((FeedReviewAction.status == status) & (FeedReviewAction.kind == "priority"))[1]


def outcome_expr() -> ColumnElement[str]:
    return case(
        (FeedReviewItem.state == "error", "error"),
        (FeedReviewItem.state == "skipped", "skipped"),
        (FeedReviewItem.state == "waiting", "pause"),
        (_exists(None, "pending"), "awaiting"),
        (_exists(None, "applied"), "applied"),
        (_exists(None, "rejected"), "rejected"),
        else_="awaiting",
    )


def _kind_expr(status: str) -> ColumnElement[str]:
    """The kind of the decision made of one status group: delete → hide → priority → metadata →
    note (spec 054 §4.1); the value of the priority comes from its latest action."""
    value = _priority_value(status)
    return case(
        (_has(status, "delete"), "delete"),
        (_has(status, "hide"), "hide"),
        (
            _has(status, "priority"),
            case((value == "5", "high"), (value == "3", "medium"), else_="low"),
        ),
        (_has(status, "metadata"), "metadata"),
        (_has(status, "note", "note_skipped"), "note"),
        else_="none",
    )


def decision_expr() -> ColumnElement[str]:
    """One aggregate pass over the item's actions, as a scalar subquery — not a dozen correlated
    EXISTS. The expression is rendered in every branch of `rank_expr`, and the EXISTS variant
    blew the query past `jit_above_cost`: Postgres spent ~5 s of LLVM compilation per request."""
    return (
        select(
            case(
                (_has("pending"), _kind_expr("pending")),
                (_has("applied"), _kind_expr("applied")),
                (_has("rejected"), _kind_expr("rejected")),
                else_="none",
            )
        )
        .where(FeedReviewAction.item_id == FeedReviewItem.id)
        .scalar_subquery()
    )


def rank_expr() -> ColumnElement[int]:
    decision = decision_expr()
    return case(
        (decision == "delete", 0),
        (decision == "hide", 1),
        (decision == "none", 2),
        (decision == "low", 3),
        (decision == "medium", 4),
        (decision == "high", 5),
        else_=2,
    )


def _status_condition(status: str) -> ColumnElement[bool] | None:
    if status == "all":
        return None
    if status == "awaiting":
        return outcome_expr().in_(("awaiting", "pause"))
    return outcome_expr() == status


def _latest_item() -> ColumnElement[bool]:
    """One card per position: its last item among all runs (spec 054 §3.2)."""
    older = aliased(FeedReviewItem)
    return FeedReviewItem.id == (
        select(func.max(older.id))
        .where(older.position_id == FeedReviewItem.position_id)
        .scalar_subquery()
    )


def _conditions(
    *, status: str = "all", decision: str = "any", run_id: int | None = None
) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if run_id is not None:
        conditions.append(FeedReviewItem.run_id == run_id)
    else:
        conditions.append(_latest_item())
    status_condition = _status_condition(status)
    if status_condition is not None:
        conditions.append(status_condition)
    if decision != "any":
        conditions.append(decision_expr() == decision)
    return conditions


# --- queue ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RunFacet:
    id: int
    thread_id: int
    title: str
    count: int


@dataclass(frozen=True)
class Summary:
    total: int = 0
    awaiting: int = 0
    applied: int = 0
    rejected: int = 0
    other: int = 0


@dataclass(frozen=True)
class Facets:
    status: dict[str, int] = field(default_factory=dict)
    decisions: dict[str, int] = field(default_factory=dict)
    runs: list[RunFacet] = field(default_factory=list)
    summary: Summary = Summary()
    pending: dict[str, int] = field(default_factory=dict)
    total: int = 0


@dataclass(frozen=True)
class QueueRow:
    item: FeedReviewItem
    run: FeedReviewRun
    run_title: str
    actions: list[FeedReviewAction]
    outcome: Outcome
    decision_kind: DecisionKind
    vacancy: Vacancy | None
    match: Match | None


@dataclass(frozen=True)
class ActiveRun:
    id: int
    title: str
    status: str
    counts: dict[str, Any]


@dataclass(frozen=True)
class QueuePage:
    items: list[QueueRow]
    facets: Facets
    total: int
    active_runs: list[ActiveRun]


def _order(direction: str) -> Any:
    return lambda column: column.asc() if direction == "asc" else column.desc()


def _sort_expression(sort: Sort) -> ColumnElement[datetime]:
    """The date key of the position (spec 054 §3.3), the same dates the feed sorts by (048 §3.3):
    `published` — the first publication, `last_published` — the last one, `first_seen` — when the
    position was discovered; without a platform date the discovery date stands in, so a duplicate
    without one does not jump over another one's real date."""
    member = aliased(Vacancy)

    def extreme(column: str, latest: bool) -> ColumnElement[datetime]:
        aggregate = func.max if latest else func.min
        return (
            select(aggregate(getattr(member, column)))
            .where(member.group_id == FeedReviewItem.position_id)
            .scalar_subquery()
        )

    if sort == "first_seen":
        return extreme("first_seen_at", False)
    if sort == "published":
        return func.coalesce(extreme("first_published_at", False), extreme("first_seen_at", False))
    return func.coalesce(extreme("last_published_at", True), extreme("first_seen_at", True))


async def _page_rows(
    session: AsyncSession, stmt: Any
) -> list[tuple[FeedReviewItem, FeedReviewRun, str]]:
    return [tuple(row) for row in (await session.execute(stmt)).all()]


def _matches_status(value: str, status: str) -> bool:
    if status == "all":
        return True
    if status == "awaiting":
        return value in ("awaiting", "pause")
    return value == status


async def _facets(
    session: AsyncSession, *, status: str, decision: str, run_id: int | None
) -> Facets:
    """The counters of the panel; computed by the same pure rules as the cards (one source)."""
    items = list(await session.scalars(select(FeedReviewItem).where(*_conditions(run_id=run_id))))
    actions: dict[int, list[FeedReviewAction]] = {item.id: [] for item in items}
    if items:
        for action in await session.scalars(
            select(FeedReviewAction).where(
                FeedReviewAction.item_id.in_([item.id for item in items])
            )
        ):
            actions[action.item_id].append(action)
    values = {
        item.id: (
            outcome(item.state, actions[item.id]),
            decision_kind(item.state, actions[item.id]),
        )
        for item in items
    }

    status_counts: dict[str, int] = {str(key): 0 for key in OUTCOMES}
    for value, _ in values.values():
        status_counts[value] += 1
    total_items = sum(status_counts.values())
    # The «Ожидают» tab includes the pauses (spec 054 §3.3).
    status_counts["awaiting"] += status_counts["pause"]
    status_counts["all"] = total_items

    decision_counts: dict[str, int] = {str(key): 0 for key in DECISION_KINDS}
    for value, kind in values.values():
        if _matches_status(value, status):
            decision_counts[kind] += 1

    run_rows = await session.execute(
        select(
            FeedReviewRun.id,
            FeedReviewRun.thread_id,
            ChatThread.title,
            func.count(FeedReviewItem.id),
        )
        .select_from(FeedReviewItem)
        .join(FeedReviewRun, FeedReviewRun.id == FeedReviewItem.run_id)
        .join(ChatThread, ChatThread.id == FeedReviewRun.thread_id)
        .group_by(FeedReviewRun.id, FeedReviewRun.thread_id, ChatThread.title)
        .order_by(FeedReviewRun.created_at.desc())
    )
    runs = [RunFacet(int(row[0]), int(row[1]), str(row[2]), int(row[3])) for row in run_rows.all()]

    visible = [
        item
        for item in items
        if _matches_status(values[item.id][0], status)
        and (decision == "any" or values[item.id][1] == decision)
    ]
    counts: dict[str, int] = {str(key): 0 for key in OUTCOMES}
    for item in visible:
        counts[values[item.id][0]] += 1
    summary = Summary(
        total=len(visible),
        awaiting=counts["awaiting"] + counts["pause"],
        applied=counts["applied"],
        rejected=counts["rejected"],
        other=counts["error"] + counts["skipped"],
    )

    pending: dict[str, int] = {}
    for item in visible:
        for action in actions[item.id]:
            if action.status == "pending":
                pending[action.kind] = pending.get(action.kind, 0) + 1

    return Facets(
        status=status_counts,
        decisions=decision_counts,
        runs=runs,
        summary=summary,
        pending=pending,
        total=summary.total,
    )


async def _active_runs(session: AsyncSession) -> list[ActiveRun]:
    rows = await session.execute(
        select(FeedReviewRun, ChatThread.title)
        .join(ChatThread, ChatThread.id == FeedReviewRun.thread_id)
        .where(FeedReviewRun.status.in_(("queued", "running")))
        .order_by(FeedReviewRun.created_at.desc())
    )
    return [ActiveRun(run.id, title, run.status, run.counts or {}) for run, title in rows.all()]


async def _page_data(
    session: AsyncSession, rows: list[tuple[FeedReviewItem, FeedReviewRun, str]]
) -> list[tuple[FeedReviewItem, FeedReviewRun, str, list[FeedReviewAction]]]:
    if not rows:
        return []
    item_ids = [row[0].id for row in rows]
    actions: dict[int, list[FeedReviewAction]] = {item_id: [] for item_id in item_ids}
    for action in await session.scalars(
        select(FeedReviewAction)
        .where(FeedReviewAction.item_id.in_(item_ids))
        .order_by(FeedReviewAction.id)
    ):
        actions[action.item_id].append(action)
    return [(item, run, title, actions[item.id]) for item, run, title in rows]


async def _representatives(
    session: AsyncSession,
    rows: list[tuple[FeedReviewItem, FeedReviewRun, str, list[FeedReviewAction]]],
) -> dict[int, Vacancy]:
    """The vacancy shown for a position: its target, else the canonical one, else any member."""
    position_ids = {row[0].position_id for row in rows}
    if not position_ids:
        return {}
    members: dict[int, list[Vacancy]] = {}
    for vacancy in await session.scalars(
        select(Vacancy).where(Vacancy.group_id.in_(position_ids)).order_by(Vacancy.id)
    ):
        members.setdefault(vacancy.group_id, []).append(vacancy)
    groups = {
        group.id: group
        for group in await session.scalars(
            select(VacancyGroup).where(VacancyGroup.id.in_(position_ids))
        )
    }
    chosen: dict[int, Vacancy] = {}
    for item, *_ in rows:
        group_members = members.get(item.position_id, [])
        if not group_members:
            continue
        by_id = {v.id: v for v in group_members}
        target = by_id.get(item.target_vacancy_id) if item.target_vacancy_id else None
        group = groups.get(item.position_id)
        canonical_id = group.canonical_vacancy_id if group is not None else None
        canonical = by_id.get(canonical_id) if canonical_id is not None else None
        chosen[item.id] = target or canonical or group_members[0]
    return chosen


async def queue(
    session: AsyncSession,
    *,
    status: Status = "awaiting",
    decision: str = "any",
    run_id: int | None = None,
    sort: Sort = "published",
    prio: bool = True,
    order: str = "desc",
    limit: int = 50,
    offset: int = 0,
    mine: Experience | None = None,
    floor: float = 0.0,
) -> QueuePage:
    """A page of the decisions queue with the facets of the current filters (spec 054 §3.3)."""
    conditions = _conditions(status=status, decision=decision, run_id=run_id)
    stmt = (
        select(FeedReviewItem, FeedReviewRun, ChatThread.title)
        .join(FeedReviewRun, FeedReviewRun.id == FeedReviewItem.run_id)
        .join(ChatThread, ChatThread.id == FeedReviewRun.thread_id)
        .where(*conditions)
    )
    direction = _order(order)
    if sort == "match" and mine:
        match = skill_match.position_match(mine, floor)
        stmt = stmt.join(VacancyGroup, VacancyGroup.id == FeedReviewItem.position_id).join(
            match, true(), isouter=True
        )
        if prio:
            stmt = stmt.order_by(direction(rank_expr()))
        stmt = stmt.order_by(
            match.c.score.is_(None),
            direction(match.c.score),
            direction(FeedReviewItem.id),
        )
    else:
        if sort == "match":
            sort = "published"
        if prio:
            stmt = stmt.order_by(direction(rank_expr()))
        stmt = stmt.order_by(direction(_sort_expression(sort)), direction(FeedReviewItem.id))
    rows = await _page_rows(session, stmt.offset(offset).limit(limit))
    data = await _page_data(session, rows)
    reps = await _representatives(session, data)
    matches: dict[int, Match | None] = {}
    if mine:
        matches = await skill_match.page_matches(
            session, [v.id for v in reps.values()], mine, floor
        )
    items = [
        QueueRow(
            item=item,
            run=run,
            run_title=title,
            actions=actions,
            outcome=outcome(item.state, actions),
            decision_kind=decision_kind(item.state, actions),
            vacancy=reps.get(item.id),
            match=matches.get(reps[item.id].id) if item.id in reps else None,
        )
        for item, run, title, actions in data
    ]
    facets = await _facets(session, status=status, decision=decision, run_id=run_id)
    return QueuePage(
        items=items,
        facets=facets,
        total=facets.total,
        active_runs=await _active_runs(session),
    )


async def matching_items(
    session: AsyncSession,
    *,
    status: Status = "awaiting",
    decision: str = "any",
    run_id: int | None = None,
) -> list[FeedReviewItem]:
    """All items under the filters — for the bulk «Применить/Отклонить отфильтрованные»."""
    return list(
        await session.scalars(
            select(FeedReviewItem).where(
                *_conditions(status=status, decision=decision, run_id=run_id)
            )
        )
    )
