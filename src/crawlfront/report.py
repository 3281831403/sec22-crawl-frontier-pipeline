"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: intake and request counters, cache counters and the busiest classes
with their counts.  It carries no clock reading and every field is built
from run state in a fixed order, so the same batch always renders the same
text and the JSON parses back to exactly the report.
"""

from __future__ import annotations

import json

from . import __version__

# The eleven documented summary columns, in a stable order.
_FIELDS = (
    "links",
    "rejected",
    "reject_reasons",
    "total",
    "filed",
    "requests",
    "emitted",
    "cache_hits",
    "cache_misses",
    "top_classes",
    "version",
)


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]

    per_kind = {}
    for record in state["records"]:
        name = record["class"]
        per_kind[name] = per_kind.get(name, 0) + 1
    # Busiest kinds: count first, name as the deterministic tie breaker.
    top_classes = [
        [name, count]
        for name, count in sorted(per_kind.items(), key=lambda pair: (-pair[1], pair[0]))[:3]
    ]

    accepted = int(stats.get("accepted", 0))
    rejected = int(stats.get("rejected", 0))
    cache_stats = state["cache"].stats()

    return {
        "links": accepted,
        "rejected": rejected,
        "reject_reasons": dict(sorted(stats.get("reject_reasons", {}).items())),
        "total": accepted + rejected,
        "filed": len(state["records"]),
        "requests": int(stats.get("requests", 0)),
        "emitted": int(stats.get("emitted", 0)),
        "cache_hits": int(cache_stats["hits"]),
        "cache_misses": int(cache_stats["misses"]),
        "top_classes": top_classes,
        "version": __version__,
    }


def render(report):
    """Render a summary as deterministic JSON text with the fixed columns."""
    return json.dumps({field: report[field] for field in _FIELDS}, indent=1)
