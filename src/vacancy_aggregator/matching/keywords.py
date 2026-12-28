"""Collection-time keyword filter (spec §4), evaluated by Postgres FTS.

Running it in Postgres keeps word-form handling identical to the in-app search: the same
`russian` + `english` configurations stem both the vacancy text and the keywords.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class KeywordMatch:
    included: bool  # at least one keyword/phrase found, or there are no keywords
    excluded: bool  # an exclude keyword found

    @property
    def accepted(self) -> bool:
        return self.included and not self.excluded

    def accepts_card(self, *, partial: bool) -> bool:
        """A missing keyword can still occur in the detail. A stop word is decisive."""
        return not self.excluded and (self.included or partial)


def _any_of(prefix: str, keywords: Sequence[str]) -> tuple[str, dict[str, str]]:
    """tsquery SQL matching any keyword; multi-word keywords are phrases."""
    if not keywords:
        return "NULL::tsquery", {}
    parts, params = [], {}
    for i, keyword in enumerate(keywords):
        name = f"{prefix}{i}"
        parts.append(
            f"(phraseto_tsquery('russian', :{name}) || phraseto_tsquery('english', :{name}))"
        )
        params[name] = keyword
    return " || ".join(parts), params


async def match_keywords(
    session: AsyncSession,
    texts: Sequence[str],
    keywords: Sequence[str],
    exclude_keywords: Sequence[str] = (),
) -> list[KeywordMatch]:
    """Evaluate keywords for a batch of texts in one query; result order follows `texts`."""
    if not texts:
        return []
    include_sql, include_params = _any_of("k", keywords)
    exclude_sql, exclude_params = _any_of("x", exclude_keywords)
    stmt = text(
        f"""
        SELECT t.i,
               coalesce(s.v @@ ({include_sql}), :no_keywords) AS included,
               coalesce(s.v @@ ({exclude_sql}), false) AS excluded
        FROM unnest(CAST(:texts AS text[])) WITH ORDINALITY AS t(txt, i),
             LATERAL (SELECT to_tsvector('russian', t.txt) || to_tsvector('english', t.txt) AS v) s
        ORDER BY t.i
        """
    ).bindparams(
        bindparam("texts", value=list(texts)),
        bindparam("no_keywords", value=not keywords),
        **include_params,
        **exclude_params,
    )
    rows = (await session.execute(stmt)).all()
    return [KeywordMatch(included=row.included, excluded=row.excluded) for row in rows]
