import pytest
from sqlalchemy import select

from vacancy_aggregator.db.models import Source, Vacancy
from vacancy_aggregator.matching.query import (
    And,
    Not,
    Or,
    QuerySyntaxError,
    Term,
    compile_query,
    parse_query,
)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("python", Term("python")),
        ("python django", And((Term("python"), Term("django")))),
        ("python AND django", And((Term("python"), Term("django")))),
        ("python OR go", Or((Term("python"), Term("go")))),
        ("a b OR c", Or((And((Term("a"), Term("b"))), Term("c")))),
        ("python -стажёр", And((Term("python"), Not(Term("стажёр"))))),
        ("NOT junior", Not(Term("junior"))),
        ('"data engineer"', Term("data engineer", phrase=True)),
        ("back*", Term("back", prefix=True)),
        (
            "python AND (django OR fastapi) -стажёр",
            And((Term("python"), Or((Term("django"), Term("fastapi"))), Not(Term("стажёр")))),
        ),
        ("c++ c#", And((Term("c++"), Term("c#")))),
        ("   ", None),
    ],
)
def test_parse(query: str, expected) -> None:
    assert parse_query(query) == expected


@pytest.mark.parametrize("query", ["(python", "python)", '"data', "python AND", "OR", "()", '""'])
def test_syntax_errors(query: str) -> None:
    with pytest.raises(QuerySyntaxError):
        parse_query(query)


DOCS = {
    "1": ("Python-разработчик", "Django, PostgreSQL. Опыт работы с бэкендом"),
    "2": ("Python стажёр", "FastAPI, обучение"),
    "3": ("Go developer", "Backend services"),
    "4": ("Senior Data Engineer", "Spark, Airflow"),
}


@pytest.mark.db
@pytest.mark.parametrize(
    ("query", "ids"),
    [
        ("разработчика", {"1"}),
        ("python AND (django OR fastapi) -стажёр", {"1"}),
        ("python OR go", {"1", "2", "3"}),
        ('"data engineer"', {"4"}),
        ('"engineer data"', set()),
        ("back*", {"3"}),
        ("бэкенд*", {"1"}),
        ("NOT python", {"3", "4"}),
    ],
)
async def test_queries_against_postgres(session, query: str, ids: set[str]) -> None:
    session.add(Source(id="s", platform="talanto", name="s"))
    for external_id, (title, text) in DOCS.items():
        session.add(
            Vacancy(source_id="s", external_id=external_id, title=title, description_text=text)
        )
    await session.flush()
    node = parse_query(query)
    found = set(
        await session.scalars(
            select(Vacancy.external_id).where(
                Vacancy.source_id == "s",  # `db` tests may leave committed vacancies behind
                compile_query(node, Vacancy.search_vector),
            )
        )
    )
    assert found == ids
