"""Dictionaries: skills (007), specializations (013), places (022), companies (021)."""

from typing import Literal

from pydantic import BaseModel

from vacancy_aggregator.api.schemas.vacancies import CompanyApplication


class SkillIn(BaseModel):
    """A skills registry item (spec 007 §2)."""

    name: str
    synonyms: list[str] = []
    not_skill: bool = False


class SkillOut(SkillIn):
    vacancies: int  # with the skill in the effective metadata


class SkillsOut(BaseModel):
    skills: list[SkillOut]
    version: str  # of the file: edits with another one get 409
    path: str
    errors: list[str]  # of the file on disk; the previous registry stays in use
    stale: int  # vacancies to re-extract with the current registry
    total: int


class SkillWrite(BaseModel):
    skill: SkillIn
    version: str | None = None


class UnknownSkill(BaseModel):
    name: str
    vacancies: int


class SpecializationIn(BaseModel):
    """A specializations registry item (spec 013 §2)."""

    name: str
    synonyms: list[str] = []
    fallback: list[str] = []


class SpecializationOut(SpecializationIn):
    vacancies: int  # with the specialization in the effective metadata


class SpecializationsOut(BaseModel):
    specializations: list[SpecializationOut]
    version: str  # of the file: edits with another one get 409
    path: str
    errors: list[str]  # of the file on disk; the previous registry stays in use
    stale: int  # vacancies to re-extract with the current registries
    total: int


class SpecializationWrite(BaseModel):
    specialization: SpecializationIn
    version: str | None = None


class UnmatchedTitle(BaseModel):
    """Vacancy titles without a specialization (spec 013 §4.2), the most frequent spelling."""

    title: str
    vacancies: int


class PlaceIn(BaseModel):
    """A node of the places registry (spec 022 §2.1): a country (with `code`), a city or a
    region."""

    kind: Literal["country", "city", "region"]
    name: str
    synonyms: list[str] = []
    code: str | None = None  # a country's ISO 3166-1 alpha-2
    country: str | None = None  # a city's country


class PlaceCityOut(BaseModel):
    name: str
    synonyms: list[str]
    vacancies: int


class PlaceCountryOut(BaseModel):
    name: str
    code: str | None
    synonyms: list[str]
    vacancies: int  # with the country or any of its cities
    cities: list[PlaceCityOut]


class PlaceRegionOut(BaseModel):
    name: str
    synonyms: list[str]
    vacancies: int


class PlacesOut(BaseModel):
    countries: list[PlaceCountryOut]
    regions: list[PlaceRegionOut]
    ignore: list[str]
    version: str  # of the file: edits with another one get 409
    path: str
    errors: list[str]  # of the file on disk; the previous registry stays in use
    stale: int  # vacancies to re-extract with the current registries
    total: int


class PlaceWrite(BaseModel):
    place: PlaceIn
    version: str | None = None


class PlaceSynonymIn(BaseModel):
    synonym: str
    version: str | None = None


class PlaceIgnoreIn(BaseModel):
    ignore: list[str]
    version: str | None = None


class PlaceIgnoreAdd(BaseModel):
    text: str
    version: str | None = None


class UnmatchedLocation(BaseModel):
    """Location strings without a single place (spec 022 §4.3), the most frequent spelling."""

    text: str
    vacancies: int


class CompanyNameOut(BaseModel):
    id: int
    name: str
    origin: str  # auto | manual (spec 021 §2)
    vacancies: int = 0


class CompanyOut(BaseModel):
    id: int
    name: str
    notes: str
    names: list[CompanyNameOut]
    vacancies: int
    applications: int


class CompanyDetail(CompanyOut):
    applications_list: list[CompanyApplication]


class CompanyPatch(BaseModel):
    name: str | None = None
    notes: str | None = None


class CompanyMerge(BaseModel):
    from_id: int


class CompanyDistinct(BaseModel):
    a_id: int
    b_id: int


class CompanyDuplicate(BaseModel):
    a: CompanyOut
    b: CompanyOut
    reason: Literal["translit", "prefix", "similar"]
