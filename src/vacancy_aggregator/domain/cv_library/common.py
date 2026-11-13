"""Kinds, levels and paging of the resume library (spec 016)."""

import hashlib
from typing import Literal

Kind = Literal["variant", "document", "snapshot", "file"]
LEVELS = ("junior", "middle", "senior", "lead")
PAGE_SIZE = 100
RECENT_APPLICATIONS = 20  # listed in a row's tooltip (spec 016 §5.3)


def sha256_of(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()
