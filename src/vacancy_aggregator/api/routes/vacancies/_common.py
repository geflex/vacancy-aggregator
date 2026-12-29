"""Helpers shared by the vacancy routes: feed items, filters, HTML."""

from typing import Any

import nh3

from vacancy_aggregator.api.deps import (
    Session,
)
from vacancy_aggregator.api.schemas import (
    CompanyApplication,
    FeedQuery,
    PublicationRef,
    VacancyItem,
)
from vacancy_aggregator.companies import registry
from vacancy_aggregator.config.models import Settings
from vacancy_aggregator.connectors.htmltext import absolute_href
from vacancy_aggregator.connectors.registry import platform_of
from vacancy_aggregator.cv.match import Experience, Match
from vacancy_aggregator.db.models import (
    Vacancy,
)
from vacancy_aggregator.domain import (
    skill_match,
    stats,
    vacancy_views,
)
from vacancy_aggregator.domain.applications import ResumeStore
from vacancy_aggregator.domain.cv import ranking_experience
from vacancy_aggregator.domain.feed import (
    FeedFilters,
)
from vacancy_aggregator.skills import SkillStore

SNIPPET_LEN = 300


def _attribute_filter(tag: str, attr: str, value: str) -> str | None:
    """A link without a scheme gets one, or is dropped (spec 001 §8.3, B71)."""
    return absolute_href(value) if tag == "a" and attr == "href" else value


def sanitize_html(html: str | None) -> str | None:
    if not html:
        return None
    return nh3.clean(
        html,
        attribute_filter=_attribute_filter,
        link_rel="noopener noreferrer nofollow",
        set_tag_attribute_values={"a": {"target": "_blank"}},
    )


def _as_text(value: Any) -> str | None:
    return str(value).strip() or None if value is not None else None


def _as_list(value: Any) -> list[str]:
    """A list field as strings: a scalar is a list of one, empty values are dropped."""
    values = value if isinstance(value, list) else [value]
    return [str(v) for v in values if v not in (None, "")]


def _application_out(row: registry.ApplicationRow) -> CompanyApplication:
    return CompanyApplication(
        vacancy_id=row.vacancy_id,
        title=row.title,
        applied_at=row.applied_at,
        stage=row.stage,
        outcome=row.outcome,
    )


async def company_fields(
    session: Session, entries: list[tuple[str | Any, int]]
) -> tuple[list[dict[str, Any]], dict[int, list[registry.ApplicationRow]]]:
    """Company fields of `(raw company, group id)` entries (spec 021 §4.3): applications to
    the company count without the entry's own position's. Also applications by company."""
    refs = await registry.refs_of(session, [raw for raw, _ in entries])
    by_company: dict[int, list[registry.ApplicationRow]] = {}
    for row in await registry.applications_of(session, {r.id for r in refs.values()}):
        by_company.setdefault(row.company_id, []).append(row)
    fields = []
    for raw, group_id in entries:
        text = _as_text(raw) if isinstance(raw, str) else None
        ref = refs.get(raw) if text else None
        others = [a for a in by_company.get(ref.id, []) if a.group_id != group_id] if ref else []
        fields.append(
            {
                "company": ref.name if ref else text,
                "company_id": ref.id if ref else None,
                "company_raw": text,
                "company_notes": ref.notes if ref else "",
                "company_applications": len(others),
                "company_last_application": _application_out(others[0]) if others else None,
            }
        )
    return fields, by_company


async def _items(
    session: Session,
    vacancies: list[Vacancy],
    *,
    feed_key: str | None = None,
    ranks: dict[int, float] | None = None,
    matches: dict[int, Match | None] | None = None,
) -> list[VacancyItem]:
    ctx = await vacancy_views.item_context(session, vacancies, feed_key)
    sources, sizes, positions = ctx.sources, ctx.sizes, ctx.positions
    by_group, pending_groups, seen_at = ctx.applications, ctx.pending_groups, ctx.seen_at

    def publication(at: Any, source_id: str) -> PublicationRef:
        """A position's date with the source's name (spec 048 §4.1)."""
        source = sources.get(source_id)
        return PublicationRef(
            at=at, source_id=source_id, source_name=source.name if source else source_id
        )

    companies, _ = await company_fields(
        session, [(positions[v.group_id].merged.get("company"), v.group_id) for v in vacancies]
    )
    members = await vacancy_views.members_by_group(session, set(positions))
    items = []
    for v, company in zip(vacancies, companies, strict=True):
        source = sources[v.source_id]
        description = v.effective_description or ""
        application = by_group.get(v.group_id)
        position = positions[v.group_id]
        group_dates = ctx.publications[v.group_id]
        items.append(
            VacancyItem(
                creation_method=v.creation_method,
                id=v.id,
                source_id=v.source_id,
                source_name=source.name,
                platform=source.platform,
                title=v.effective_title,
                url=v.url,
                published_at=v.published_at,
                first_seen_at=v.first_seen_at,
                first_publication=publication(group_dates.first_at, group_dates.first_source_id),
                last_publication=publication(group_dates.last_at, group_dates.last_source_id),
                snippet=description[:SNIPPET_LEN] + ("…" if len(description) > SNIPPET_LEN else ""),
                metadata=position.merged,  # the position's values (spec 006 §3.4)
                metadata_origins=vacancy_views.position_origins(
                    position, members.get(v.group_id, [v])
                ),
                group_id=v.group_id,
                group_size=sizes.get(v.group_id, 1),
                group_conflicts=len(position.conflicts or []),
                is_canonical=position.canonical_vacancy_id == v.id,
                is_new=feed_key is not None and (seen_at is None or v.first_seen_at > seen_at),
                hidden=position.hidden,
                hide_reasons=position.hide_reasons,
                returned_at=position.returned_at,
                hidden_auto=position.hidden_auto,
                returned_changes=position.returned_changes or [],
                is_archived=v.is_archived,
                has_overrides=bool(v.manual_metadata),
                rank=(ranks or {}).get(v.id),
                match=(matches or {}).get(v.id),
                priority=position.priority,
                notes=position.notes,
                stage=application.stage if application else None,
                outcome=application.outcome if application else None,
                other_application=application is not None and application.vacancy_id != v.id,
                link_pending=v.link_pending,
                link_score=v.link_score,
                group_pending=v.group_id in pending_groups,
                compare_with=ctx.compare_with(v),
                followed_platform=platform_of(v.followed_url),
                **company,
            )
        )
    return items


def _delete_files(resumes: ResumeStore, paths: list[str]) -> None:
    for path in paths:
        resumes.delete(path)


async def _filters(session: Session, settings: Settings, query: FeedQuery) -> FeedFilters:
    filters = query.to_filters()
    if query.expired_on is not None:  # spec 014 §5.2
        day = query.expired_on
        expired = await stats.expired_positions(session, settings, day, day)
        filters.group_ids = sorted(expired.get(day, ()))
    return filters


async def _ranked_filters(
    session: Session, settings: Settings, store: SkillStore, query: FeedQuery
) -> tuple[FeedFilters, Experience]:
    """The filters with «my skills» to score by, shared by everything the feed's filters drive:
    the database applies the match range (spec 011 §6.8). An empty profile has no scores, so the
    range is not applied (§6.7)."""
    filters = await _filters(session, settings, query)
    mine = await ranking_experience(session, store.load(), query.rank_by, query.rank_document)
    filters.mine, filters.match_floor = mine, skill_match.match_floor(settings)
    return filters, mine


def _feed_key(source_id: str | None) -> str:
    return f"source:{source_id}" if source_id else "all"
