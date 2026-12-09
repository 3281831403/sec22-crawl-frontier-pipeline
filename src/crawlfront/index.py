"""Filing and scoring for links.

Every accepted item is filed under each target wave, so a request can
walk a short list instead of the whole table.  The score is a plain estimate of
how well the item survives the target.

Serialisation writes the whole structure out as JSON with one space of
indentation: easy to inspect by hand, which matters while the table is still
moving.

One unit is charged per item and target placement.
"""

from __future__ import annotations

import json
import time

from . import Meter

WAVES = (
    {"name": "w_near", "depth": 2, "weight": 512},
    {"name": "w_mid", "depth": 5, "weight": 2048},
    {"name": "w_deep", "depth": 9, "weight": 8192},
    {"name": "w_open", "depth": 12, "weight": 20000},
)

WAVE_BY_NAME = {tgt["name"]: tgt for tgt in WAVES}


SCORE_MAX = 1000

_MAGIC = "FRT1"


def score_of(record, tgt):
    """Predicted score for one item at one target."""
    return round((400 + 4 * record["prio"] - 20 * record["depth"] - record["age"] / 600), 3)


def feeds(record, tgt):
    """True when the item can be handled at all."""
    return True


def _structure(records, postings):
    return {
        "records": list(records),
        "waves": [dict(tgt) for tgt in WAVES],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every item under every target; one unit per placement."""
    meter = meter if meter is not None else Meter()
    postings = {tgt["name"]: [] for tgt in WAVES}
    for record in records:
        for tgt in WAVES:
            meter.charge(1)
            postings[tgt["name"]].append(record["id"])
    return _structure(records, postings)


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "magic": _MAGIC,
        "written_at": round(time.time(), 6),
        "records": index["records"],
        "postings": index["postings"],
    }
    return json.dumps(payload, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    postings = {name: list(ids) for name, ids in payload["postings"].items()}
    return _structure(payload["records"], postings)
