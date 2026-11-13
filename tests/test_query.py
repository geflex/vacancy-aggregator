import pytest
from sqlalchemy import select

from vacancy_aggregator.db.models import Source, Vacancy
from vacancy_aggregator.domain import position_sync
from vacancy_aggregator.domain.feed import search_texts
from vacancy_aggregator.matching.query import (
    And,
    Not,
    Or,
    QuerySyntaxError,
    Term,
    compile_query,
    exact_pattern,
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
        ("'data engineer'", Term("data engineer", phrase=True)),
        ('"data engineer"', Term("data engineer", phrase=True, exact=True)),
        (
            '"it\'s" \'say "hi"\'',
            And((Term("it's", phrase=True, exact=True), Term('say "hi"', phrase=True))),
        ),
        ("don't", Term("don't")),
        ('-"a b" -(c)', And((Not(Term("a b", phrase=True, exact=True)), Not(Term("c"))))),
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


@pytest.mark.parametrize(
    "query", ["(python", "python)", '"data', "'data", "python AND", "OR", "()", '""', "''"]
)
def test_syntax_errors(query: str) -> None:
    with pytest.raises(QuerySyntaxError):
        parse_query(query)


def test_exact_pattern() -> None:
    assert exact_pattern("c++  dev") == r"(?<![[:alnum:]_])c\+\+\s+dev(?![[:alnum:]_])"


DOCS = {
    "1": ("Python-разработчик", "Django, PostgreSQL. Опыт работы с бэкендом"),
    "2": ("Python стажёр", "FastAPI, обучение"),
    "3": ("Go developer", "Backend services"),
    "4": ("Senior Data Engineer", "Spark, Airflow"),
    "5": ("Аналитик данных", "Пишет Данил, C++ не нужен"),
    "6": ("Данилов и партнёры", "Ищем data  engineers"),
}


@pytest.mark.db
@pytest.mark.parametrize(
    ("query", "ids"),
    [
        ("разработчика", {"1"}),
        ("python AND (django OR fastapi) -стажёр", {"1"}),
        ("python OR go", {"1", "2", "3"}),
        ("'data engineer'", {"4", "6"}),
        ("'engineer data'", set()),
        ('"data engineer"', {"4"}),
        ('"DATA ENGINEERS"', {"6"}),
        ('"engineer data"', set()),
        ("данил", {"5", "6"}),  # the stemmer: «данных», «Данил», «Данилов» — one stem
        ('"данил"', {"5"}),
        ('"данных"', {"5"}),
        ('"c++"', {"5"}),
        ('-"данил" "data engineer"', {"4"}),
        ("back*", {"3"}),
        ("бэкенд*", {"1"}),
        ("NOT python", {"3", "4", "5", "6"}),
    ],
)
async def test_queries_against_postgres(session, query: str, ids: set[str]) -> None:
    session.add(Source(id="s", platform="talanto", name="s"))
    for external_id, (title, text) in DOCS.items():
        position_sync.new_vacancy(
            session,
            Vacancy(source_id="s", external_id=external_id, title=title, description_text=text),
        )
    await position_sync.apply(session)
    node = parse_query(query)
    found = set(
        await session.scalars(
            select(Vacancy.external_id).where(
                Vacancy.source_id == "s",  # `db` tests may leave committed vacancies behind
                compile_query(node, Vacancy.search_vector, search_texts()),
            )
        )
    )
    assert found == ids
