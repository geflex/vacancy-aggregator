"""Skill similarity of the duplicates panel (spec 042 §4.2)."""

from vacancy_aggregator.domain.duplicates import dice, passes_filters, skill_names


def test_skill_names_drop_blanks_and_case_twins() -> None:
    metadata = {
        "skills": [
            {"name": " Python "},
            {"name": "python", "optional": True},
            {"name": ""},
            {"name": "FastAPI", "min_years": 2},
        ]
    }
    assert skill_names(metadata) == ["Python", "FastAPI"]
    assert skill_names({"skills": ["Go", " go ", None]}) == ["Go"]
    assert skill_names({}) == []


def test_dice_coefficient() -> None:
    assert dice([], ["Python"]) == 0.0
    assert dice(["Python", "Django"], ["python", "Django"]) == 1.0
    # 2 * 2 / (2 + 3)
    assert dice(["Python", "Django"], ["Python", "Django", "FastAPI"]) == 0.8
    assert dice(["Python"], ["Go"]) == 0.0


def test_grade_filter_needs_both_sides() -> None:
    def check(grade, other, skip=True) -> bool:
        return passes_filters(
            grade=grade,
            other_grade=other,
            roles=None,
            other_roles=None,
            skip_other_grade=skip,
            skip_other_role=False,
        )

    assert not check("senior", "junior")
    assert check("senior", "middle", skip=False)  # the checkbox is off
    assert check("senior", None)  # one side without a grade stays
    assert check(None, "junior")
    assert check("Senior", "senior")  # case does not matter


def test_role_filter_needs_both_sides_and_no_intersection() -> None:
    def check(roles, other, skip=True) -> bool:
        return passes_filters(
            grade=None,
            other_grade=None,
            roles=roles,
            other_roles=other,
            skip_other_grade=False,
            skip_other_role=skip,
        )

    assert not check(["Backend"], ["Management"])
    assert check(["Backend"], ["Management"], skip=False)
    assert check(["Backend", "Data"], ["Data", "ML"])  # they intersect
    assert check(["Backend"], [])  # one side without roles stays
    assert check([], ["Management"])
    assert check("Backend", "backend")  # a scalar and a case twin intersect
