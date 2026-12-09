"""Request validation and result assembly.

A request must carry exactly the documented keys with the documented types and
ranges; anything else is rejected by :func:`validate` before state is touched,
so a bad request cannot change counters, the cache, emitted answers or any
serialized output.

Assembly walks the wave's postings, which are already ordered best first.
Items outside the wave's depth and weight limits were never filed there, so
every examined item is eligible.  The walk stops as soon as the limit of
floor-passing items is collected or the ordering drops below the floor.

One unit is charged per item examined on a cache miss; a cache hit does the
work once, at admission time.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
LIMIT_MAX = 50

_FIELDS = ("wave", "min_score", "limit")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != set(_FIELDS):
        return False, "bad_keys"
    wave, floor, limit = spec["wave"], spec["min_score"], spec["limit"]
    if not isinstance(wave, str) or wave not in index_mod.WAVE_BY_NAME:
        return False, "bad_target"
    if not _is_int(floor) or not (0 <= floor <= SCORE_MAX):
        return False, "bad_floor"
    if not _is_int(limit) or not (1 <= limit <= LIMIT_MAX):
        return False, "bad_limit"
    return True, ""


def _hit(record, name, score):
    return {
        "id": record["link"],
        "wave": name,
        "quality": score,
        "prio": record["prio"],
    }


def _assemble(index, name, tgt, floor, limit, meter):
    by_id = {record["id"]: record for record in index["records"]}
    hits = []
    for item_id in index["postings"][name]:
        meter.charge(1)
        record = by_id[item_id]
        score = index_mod.score_of(record, tgt)
        if score < floor:
            # Postings are score ordered; nothing later can pass the floor.
            break
        hits.append(_hit(record, name, score))
        if len(hits) >= limit:
            break
    return hits


def run(index, cache, spec, meter=None):
    """Assemble the hits for one validated request."""
    meter = meter if meter is not None else Meter()
    name = spec["wave"]
    limit = spec["limit"]
    floor = spec["min_score"]
    tgt = index_mod.WAVE_BY_NAME[name]

    cached = cache.get(spec)
    if cached is not None:
        return cached
    hits = _assemble(index, name, tgt, floor, limit, meter)
    cache.put(spec, hits)
    # A zero capacity store admits nothing, so the fresh result is returned
    # directly; it is a list of newly built dicts the caller cannot share.
    return hits
