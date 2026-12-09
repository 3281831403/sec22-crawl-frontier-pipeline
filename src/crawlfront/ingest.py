"""Intake for raw manifest lines.

A manifest line has six pipe separated segments::

    link|class|depth|weight|prio|age

Intake is strict: any line that does not match the documented shape is dropped
and counted under one of the rejection reason codes below. Nothing about a
rejected line ever reaches a later stage or an answer.

Each line is charged exactly one unit (one manifest line handled), regardless
of whether it is kept or rejected.
"""

from __future__ import annotations

import re

from . import Meter

CLASSES = ('page', 'api', 'asset')

# Reasons a line may be rejected; the sum of every reason's count equals the
# total number of rejected lines.
REASON_BAD_FIELDS = "bad_fields"
REASON_BAD_LINK = "bad_link"
REASON_BAD_CLASS = "bad_class"
REASON_BAD_DEPTH = "bad_depth"
REASON_BAD_WEIGHT = "bad_weight"
REASON_BAD_PRIO = "bad_prio"
REASON_BAD_AGE = "bad_age"

LINK_RE = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
DIGITS_RE = re.compile(r"[0-9]{1,7}\Z")

DEPTH_MIN, DEPTH_MAX = 0, 12
WEIGHT_MIN, WEIGHT_MAX = 1, 20000
PRIO_MIN, PRIO_MAX = 0, 100
AGE_MIN, AGE_MAX = 0, 2592000


def clean_class(kind):
    """Normalise a kind spelling: trimmed and lower case."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def _unsigned(text):
    """Parse a non-negative integer field, or ``None`` when it is not one."""
    if not DIGITS_RE.match(text):
        return None
    return int(text)


def parse_line(line, reasons):
    """Validate one line.

    Returns a record dict when the line is accepted, otherwise ``None`` (the
    rejection is counted in ``reasons``).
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
    """Split raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the
    number of lines dropped for it; every rejected line is counted under
    exactly one code.  One unit is charged per input line.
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
