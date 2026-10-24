"""talanto mapping on recorded responses (no browser, no network)."""

import json
from pathlib import Path

from vacancy_aggregator.connectors.talanto import to_vacancy
from vacancy_aggregator.domain.fields import validate_value

FIXTURES = Path(__file__).parent / "fixtures" / "talanto"
LIST = json.loads((FIXTURES / "list.json").read_text(encoding="utf-8"))
DETAILS = json.loads((FIXTURES / "details.json").read_text(encoding="utf-8"))


def _vacancies():
    return [to_vacancy(item, DETAILS.get(item["id"])) for item in LIST["items"]]


def test_list_with_details() -> None:
    vacancies = _vacancies()
    assert len(vacancies) == 4
    for v in vacancies:
        assert v.url == f"https://talanto.work/jobs/{v.external_id}"
        assert v.published_at is not None and v.published_at.tzinfo is not None
        for key, value in v.metadata.items():
            validate_value(key, value)  # normalized fields have valid types/enums


def test_detail_gives_description_and_salary() -> None:
    with_salary = next(v for v in _vacancies() if "salary_from" in v.metadata)
    assert with_salary.description_html and "<" in with_salary.description_html
    assert with_salary.description_text and "<" not in with_salary.description_text
    assert with_salary.metadata["salary_currency"] == "RUB"
    assert with_salary.metadata["salary_period"] == "month"


def test_locked_vacancy_has_no_description_and_masked_company_dropped() -> None:
    locked = next(v for v in _vacancies() if v.metadata.get("talanto.locked"))
    assert locked.description_text is None
    assert "company" not in locked.metadata
