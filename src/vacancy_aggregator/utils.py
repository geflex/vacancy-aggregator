from collections.abc import Iterator
from enum import Enum
from typing import Literal


class _Unset(Enum):
    UNSET = "UNSET"

    def __repr__(self) -> str:
        return "UNSET"

    def __bool__(self) -> bool:
        return False


UNSET = _Unset.UNSET
type Unset = Literal[_Unset.UNSET]


class Range:
    def __init__(self, end: int):
        self._end = end
        self._current = 0

    def __iter__(self) -> Iterator[int]:
        if self._current > 0:
            raise RuntimeError("Range object can be iterated only once")
        for i in range(self._end):
            self._current = i
            yield i

    @property
    def current(self) -> int:
        return self._current

    @property
    def is_last_iteration(self) -> bool:
        return self._current + 1 >= self._end
