"""Crawl frontier wave scheduling pipeline

A crawler keeps a small ladder of waves.  Every discovered link is filed
under the waves that can take it, and a scheduling request picks the links
with the best readiness score for one wave.

Stages talk to each other through plain dicts.  The shapes below are part of the
public contract and must stay stable:

    Record = {"id": int, "link": str, "class": str, "depth": int,
              "weight": int, "prio": int, "age": int}
    Hit    = {"id": str, "wave": str, "quality": int, "prio": int}
    Request = {"wave": str, "min_score": int, "limit": int}
    State  = see :mod:`crawlfront.pipeline`

Target waves are ``w_near``, ``w_mid``, ``w_deep`` and ``w_open``; the wave
table lives in :mod:`crawlfront.index`.

Work is accounted in abstract units.  Every stage charges a unit for each item
it touches (a manifest line, a filed item, a posting entry, an emitted hit).
When a caller supplies a meter the stage charges that one, otherwise it charges
a throw-away meter; that keeps the accounting free of module level state and
reproducible from run to run.
"""

__all__ = ["Meter", "__version__"]

__version__ = "1"


class Meter:
    """Accumulates abstract work units."""

    __slots__ = ("ops",)

    def __init__(self):
        self.ops = 0

    def charge(self, units=1):
        units = int(units)
        if units > 0:
            self.ops += units

    def reset(self):
        self.ops = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Meter(ops=%d)" % self.ops
