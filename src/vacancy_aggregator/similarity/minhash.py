"""MinHash + LSH banding for candidate generation (plan §5.3, plan B).

Word sets (≥3 chars) of `similarity_text` are signed with NUM_PERM hash permutations; signatures
are cut into BANDS bands of ROWS values. Two texts become candidates when any band matches.
With 32 bands × 2 rows the candidate curve is ~0.5 at Jaccard 0.15 and ~0.97 at 0.35, so the
trigram threshold applied afterwards (typically 0.3+) loses very little recall.

Kept free of app imports: the migration that backfills existing rows uses it too.
"""

import hashlib
import random
import re

NUM_PERM = 64
BANDS = 32
ROWS = NUM_PERM // BANDS
_PRIME = (1 << 61) - 1
_MASK64 = (1 << 64) - 1
_rng = random.Random(20261024)  # fixed: signatures must be stable across processes
_PERMS = [(_rng.randrange(1, _PRIME), _rng.randrange(0, _PRIME)) for _ in range(NUM_PERM)]
_WORD_RE = re.compile(r"\w{3,}")


def _hash64(token: str) -> int:
    return int.from_bytes(hashlib.blake2b(token.encode(), digest_size=8).digest(), "little")


def signature(text: str) -> list[int]:
    hashes = {_hash64(w) for w in _WORD_RE.findall(text.lower())}
    if not hashes:
        return []
    return [min((a * h + b) % _PRIME for h in hashes) for a, b in _PERMS]


def bands(sig: list[int]) -> list[tuple[int, int]]:
    """(band index, signed 64-bit band hash) pairs for the vacancy_lsh table."""
    result = []
    for band in range(BANDS if sig else 0):
        chunk = ",".join(map(str, sig[band * ROWS : (band + 1) * ROWS]))
        value = _hash64(f"{band}:{chunk}")
        result.append((band, value - (1 << 64) if value >= 1 << 63 else value))
    return result


def band_rows(vacancy_id: int, text: str) -> list[dict[str, int]]:
    return [
        {"vacancy_id": vacancy_id, "band": band, "hash": value}
        for band, value in bands(signature(text))
    ]
