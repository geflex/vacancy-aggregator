"""Merging a position's metadata from its vacancies (spec 006 §3)."""

from vacancy_aggregator.domain.merge import Member, merge


def member(id_: int, platform=None, extracted=None, manual=None, pending=False) -> Member:
    platform, extracted = platform or {}, extracted or {}
    return Member(
        id=id_,
        source_metadata={**platform, **extracted},
        manual_metadata=manual or {},
        metadata_origin={
            **dict.fromkeys(platform, "platform"),
            **dict.fromkeys(extracted, "extracted"),
        },
        pending=pending,
    )


def test_empty_is_filled_from_the_other():
    m = merge([member(1, {"company": "Acme"}), member(2)], 1)
    assert m.metadata == {"company": "Acme"}
    assert m.fields["company"].status == "filled"


def test_equal_values_ignore_case_and_spaces():
    m = merge([member(1, {"company": "Acme  Corp"}), member(2, {"company": "acme corp"})], 1)
    assert m.fields["company"].status == "same"
    assert m.metadata["company"] == "Acme  Corp"
    assert not m.conflicts


def test_lists_are_united_in_members_order():
    m = merge(
        [member(2, {"location": ["Remote", "Москва"]}), member(1, {"location": ["москва"]})], 1
    )
    assert m.metadata["location"] == ["москва", "Remote"]  # canonical first
    assert m.fields["location"].status == "union"


def test_skills_united_by_name_details_from_the_most_trusted():
    a = member(1, {"skills": [{"name": "Python"}, {"name": "Kafka"}]})
    b = member(
        2, manual={"skills": [{"name": "python", "min_years": 3}, {"name": "Go", "optional": True}]}
    )
    m = merge([a, b], 1)
    assert m.metadata["skills"] == [
        {"name": "Python", "min_years": 3},
        {"name": "Kafka"},
        {"name": "Go", "optional": True},
    ]


def test_platform_beats_extracted_without_a_conflict():
    m = merge([member(1, extracted={"seniority": "middle"}), member(2, {"seniority": "senior"})], 1)
    assert m.metadata["seniority"] == "senior"
    assert m.fields["seniority"].status == "by_trust"
    assert not m.conflicts


def test_manual_beats_platform():
    m = merge(
        [
            member(1, {"seniority": "senior"}),
            member(2, {"seniority": "middle"}, manual={"seniority": "lead"}),
        ],
        1,
    )
    assert m.metadata["seniority"] == "lead"


def test_same_trust_differing_is_a_conflict_with_canonical_value_meanwhile():
    m = merge([member(1, {"seniority": "senior"}), member(2, {"seniority": "middle"})], 2)
    assert m.conflicts == ["seniority"]
    assert m.metadata["seniority"] == "middle"


def test_salary_is_one_field():
    a = member(1, {"salary_from": 300000, "salary_currency": "RUB"})
    b = member(2, {"salary_from": 4000, "salary_currency": "USD", "salary_period": "month"})
    m = merge([a, b], 1)
    assert m.conflicts == ["salary"]
    assert m.metadata == {"salary_from": 300000, "salary_currency": "RUB"}  # not mixed with b's


def test_resolution_from_a_member_follows_its_value():
    a, b = member(1, {"seniority": "senior"}), member(2, {"seniority": "middle"})
    m = merge([a, b], 1, {"seniority": {"from": 2}})
    assert m.metadata["seniority"] == "middle"
    assert m.fields["seniority"].status == "resolved"
    assert not m.conflicts


def test_resolution_value_and_salary_resolution():
    a = member(1, {"salary_from": 1, "salary_currency": "RUB"})
    b = member(2, {"salary_from": 2, "salary_currency": "USD"})
    m = merge([a, b], 1, {"salary": {"from": 2}, "company": {"value": "Acme"}})
    assert m.metadata == {"salary_from": 2, "salary_currency": "USD", "company": "Acme"}
    assert m.confirmed["company"] == "Acme"


def test_resolution_from_a_gone_member_is_ignored():
    m = merge(
        [member(1, {"seniority": "senior"}), member(2, {"seniority": "middle"})],
        1,
        {"seniority": {"from": 9}},
    )
    assert m.conflicts == ["seniority"]


def test_pending_members_are_not_merged_but_shown():
    m = merge(
        [member(1, {"company": "A"}), member(2, {"company": "B", "tags": ["x"]}, pending=True)], 1
    )
    assert m.metadata == {"company": "A"}
    assert m.fields["company"].values[2] == ("B", 2)


def test_confirmed_skips_extracted_values():
    m = merge([member(1, extracted={"company": "A"}), member(2, {"tags": ["x"]})], 1)
    assert m.metadata == {"company": "A", "tags": ["x"]}
    assert m.confirmed == {"tags": ["x"]}


def test_single_member_equals_its_effective_metadata():
    a = member(
        1, {"company": "A", "salary_to": 5, "extra.k": "v"}, manual={"company": None, "tags": []}
    )
    m = merge([a], 1)
    assert m.metadata == {"salary_to": 5, "extra.k": "v"}


def test_extra_fields_differ_without_a_conflict():
    m = merge([member(1, {"tg.views": 10}), member(2, {"tg.views": 99})], 2)
    assert m.fields["tg.views"].status == "differs"
    assert m.metadata["tg.views"] == 99 and not m.conflicts
