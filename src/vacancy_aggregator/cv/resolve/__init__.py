"""A variant resolved against the profile: what the resume shows, and what is wrong with it
(spec 009 §4, §5; plan §3). Pure: profile, merged overrides, registry and today in.

`ref` of an issue or an element state is the element's path, `companies.<id>.achievements.<id>`:
the editor jumps to it.
"""

from vacancy_aggregator.cv.resolve.dates import (
    _interval as _interval,  # used by tests
)
from vacancy_aggregator.cv.resolve.dates import (
    experience_months,
    filename,
    union_months,
    years_of_experience,
)
from vacancy_aggregator.cv.resolve.models import (
    ElementState,
    Issue,
    RCompany,
    RContact,
    REducation,
    Resolution,
    ResolvedCv,
    RItem,
    RLanguage,
    RLayout,
    RProjectGroup,
    RSkillGroup,
)
from vacancy_aggregator.cv.resolve.resolver import (
    DEFAULT_FILENAME,
    DEFAULT_LANG,
    DEFAULT_LEVEL,
    DEFAULT_MARKDOWN_TEMPLATE,
    DEFAULT_TEMPLATE,
    DEFAULT_TEXT_TEMPLATE,
    resolve,
)

__all__ = [
    "DEFAULT_FILENAME",
    "DEFAULT_LANG",
    "DEFAULT_LEVEL",
    "DEFAULT_MARKDOWN_TEMPLATE",
    "DEFAULT_TEMPLATE",
    "DEFAULT_TEXT_TEMPLATE",
    "ElementState",
    "Issue",
    "RCompany",
    "RContact",
    "REducation",
    "RItem",
    "RLanguage",
    "RLayout",
    "RProjectGroup",
    "RSkillGroup",
    "Resolution",
    "ResolvedCv",
    "experience_months",
    "filename",
    "resolve",
    "union_months",
    "years_of_experience",
]
