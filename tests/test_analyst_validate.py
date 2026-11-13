"""Spec 025 §5 p.3: the check of the model's query before it runs."""

import pytest

from vacancy_aggregator.analyst.validate import SqlError, validate


@pytest.mark.parametrize(
    "sql",
    [
        "select count(*) from analyst.vacancies",
        "SELECT title FROM vacancies v WHERE v.title ~* 'python';",
        "with s as (select vacancy_id, skill from analyst.vacancy_skills)"
        " select skill, count(*) from s group by 1 order by 2 desc limit 10",
        "select v.platform, avg(m.score) from analyst.vacancies v"
        " join analyst.vacancy_match m on m.vacancy_id = v.id group by 1",
        "select g, count(*) from generate_series(1, 3) g, analyst.sources group by 1",
        "select percentile_cont(0.5) within group (order by salary_from)"
        " from analyst.vacancies where salary_currency = 'RUB'",
        "select 1 union all select count(*) from analyst.runs",
        "select date_trunc('week', published_at), count(*) from analyst.vacancies"
        " where published_at > now() - interval '30 days' group by 1",
    ],
)
def test_allowed(sql: str) -> None:
    checked = validate(sql)
    assert not checked.sql.endswith(";")


def test_views_and_virtual_views() -> None:
    checked = validate(
        "with s as (select * from analyst.vacancy_missing_skills)"
        " select * from s join vacancies v on v.id = s.vacancy_id"
    )
    assert checked.views == {"vacancy_missing_skills", "vacancies"}
    assert checked.virtual_views == {"vacancy_missing_skills"}
    places = validate(
        "select p.country, count(*) from vacancy_places vp join places p using (place) group by 1"
    )
    assert places.virtual_views == {"places"}
    # a CTE of the same name shadows the view: nothing to compute
    assert validate("with vacancy_match as (select 1 x) select * from vacancy_match").views == set()


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        ("", "пустой"),
        ("select 1; select 2", "ровно один"),
        ("delete from vacancies", "только запросы SELECT"),
        ("with d as (delete from vacancies returning *) select * from d", "DELETE"),
        ("select * into t from analyst.vacancies", "INTO"),
        ("select * from analyst.vacancies for update", "LOCK"),
        ("show all", "только запросы SELECT"),
        ("explain select 1", "только запросы SELECT"),
        ("select pg_sleep(10)", "pg_sleep"),
        ("select pg_catalog.pg_sleep(1)", "функции со схемой"),
        ("select set_config('role', 'va', false)", "set_config"),
        ("select query_to_xml('select 1', true, true, '')", "query_to_xml"),
        ("select * from cv_profile", "нет таблицы cv_profile"),
        ("select * from public.vacancies", "схема public"),
        ("select * from pg_catalog.pg_class", "схема pg_catalog"),
        ("select * from information_schema.tables", "схема information_schema"),
        ("select * from analyst.vacancies where id = $1", "параметры"),
        ("selec 1 from", "не разбирается"),
    ],
)
def test_refused(sql: str, reason: str) -> None:
    with pytest.raises(SqlError, match=reason):
        validate(sql)
