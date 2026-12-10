"""Intake for raw manifest lines.

A manifest line has six pipe separated segments::

    link|class|depth|weight|prio|age

Intake is strict: any line that does not match the documented shape and range
rules is dropped and counted under exactly one rejection reason code.  The
rules here mirror the independent reader used by the contract checks, so a
line accepted here is exactly a line the ground-truth reader keeps.

Each line is charged exactly one unit (one manifest line handled), regardless
of whether it is kept or rejected.
"""

from __future__ import annotations

import re

from . import Meter

CLASSES = ('page', 'api', 'asset')

# Rejection reason codes.  Every rejected line is counted under exactly one
# code, so ``sum(reject_reasons.values())`` always equals the rejected total.
REASON_BAD_FIELDS = "bad_fields"
REASON_BAD_LINK = "bad_link"
REASON_BAD_CLASS = "bad_class"
REASON_BAD_DEPTH = "bad_depth"
REASON_BAD_WEIGHT = "bad_weight"
REASON_BAD_PRIO = "bad_prio"
REASON_BAD_AGE = "bad_age"

REASON_CODES = (
    REASON_BAD_FIELDS,
    REASON_BAD_LINK,
    REASON_BAD_CLASS,
    REASON_BAD_DEPTH,
    REASON_BAD_WEIGHT,
    REASON_BAD_PRIO,
    REASON_BAD_AGE,
)

# Same grammars and ranges as the independent reference reader.
LINK_RE = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
DIGITS_RE = re.compile(r"[0-9]{1,7}\Z")

DEPTH_MIN, DEPTH_MAX = 0, 12
WEIGHT_MIN, WEIGHT_MAX = 1, 20000
PRIO_MIN, PRIO_MAX = 0, 100
AGE_MIN, AGE_MAX = 0, 2592000


def clean_class(kind):
    """Normalise a kind spelling: lower case, matching the reference read."""
    return kind.lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def _unsigned(text):
    """Parse a non-negative integer field, or ``None`` when it is not digits."""
    if not isinstance(text, str) or not DIGITS_RE.match(text):
        return None
    return int(text)


def parse_line(line, reasons):
    """Validate one raw line.

    Returns a record dict (without ``id``) when the line is accepted, otherwise
    ``None`` and increments exactly one bucket in ``reasons``.
    """
    parts = line.strip().split("|")
    if len(parts) != 6:
        _bump(reasons, REASON_BAD_FIELDS)
        return None
    link, name, depth_text, weight_text, prio_text, age_text = parts

    if not LINK_RE.match(link):
        _bump(reasons, REASON_BAD_LINK)
        return None

    kind = clean_class(name)
    if kind not in CLASSES:
        _bump(reasons, REASON_BAD_CLASS)
        return None

    depth = _unsigned(depth_text)
    if depth is None or not (DEPTH_MIN <= depth <= DEPTH_MAX):
        _bump(reasons, REASON_BAD_DEPTH)
        return None

    weight = _unsigned(weight_text)
    if weight is None or not (WEIGHT_MIN <= weight <= WEIGHT_MAX):
        _bump(reasons, REASON_BAD_WEIGHT)
        return None

    prio = _unsigned(prio_text)
    if prio is None or not (PRIO_MIN <= prio <= PRIO_MAX):
        _bump(reasons, REASON_BAD_PRIO)
        return None

    age = _unsigned(age_text)
    if age is None or not (AGE_MIN <= age <= AGE_MAX):
        _bump(reasons, REASON_BAD_AGE)
        return None

    return {
        "link": link,
        "class": kind,
        "depth": depth,
        "weight": weight,
        "prio": prio,
        "age": age,
    }


def parse_lines(lines, meter=None):
    """Parse raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a reason code to the
    number of lines dropped for it.  Record ids are assigned in acceptance
    order starting at 0.  One unit is charged per input line.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        record = parse_line(line, reasons)
        if record is not None:
            record["id"] = len(records)
            records.append(record)
    return records, reasons
