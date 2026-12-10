"""Filing and scoring for links.

Every accepted item is filed under each target wave whose depth and weight
limits it satisfies, so a request walks only the postings for its wave.
Postings are ordered best first (score descending, link ascending), which
lets assembly stop as soon as the limit of floor-passing hits is reached or
the ordering drops below the floor.

The score is the integer readiness estimate shared with the planning
contract and is clamped to ``[0, SCORE_MAX]``.  It depends only on the
item's own fields, so every wave computes the same score for one item.

Serialization is a compact, deterministic, self-describing binary payload:
it carries no clock reading, identical batches always encode to identical
bytes regardless of intake order, and a decode/encode round trip reproduces
the original bytes exactly.
"""

from __future__ import annotations

from . import Meter

WAVES = (
    {"name": "w_near", "depth": 2, "weight": 512},
    {"name": "w_mid", "depth": 5, "weight": 2048},
    {"name": "w_deep", "depth": 9, "weight": 8192},
    {"name": "w_open", "depth": 12, "weight": 20000},
)

WAVE_BY_NAME = {tgt["name"]: tgt for tgt in WAVES}

SCORE_MIN = 0
SCORE_MAX = 1000

_MAGIC = b"FRT1"
_FORMAT_VERSION = 2

_CLASS_ID = {"page": 0, "api": 1, "asset": 2}
_CLASS_NAME = ("page", "api", "asset")

# Total ordering used to canonicalize a batch before filing/serializing, so
# the same set of lines yields the same index no matter the arrival order.
_CANON_KEY = ("link", "class", "depth", "weight", "prio", "age")

# Link suffix alphabet for the intake grammar [a-z0-9_-]{0,15}; every valid
# suffix character has a unique 6-bit code.
_SUFFIX_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz_-"
_SUFFIX_CODE = {char: index for index, char in enumerate(_SUFFIX_ALPHABET)}

# Per-record bit field widths, in write order:
#   leading letter 5 | suffix length 4 | suffix chars 6 each |
#   class 2 | depth 4 | weight-1 15 | prio 7 | age 22
_WIDTH_LETTER = 5
_WIDTH_SUFFIX_LEN = 4
_WIDTH_SUFFIX_CHAR = 6
_WIDTH_CLASS = 2
_WIDTH_DEPTH = 4
_WIDTH_WEIGHT = 15
_WIDTH_PRIO = 7
_WIDTH_AGE = 22


def score_of(record, tgt=None):
    """Integer readiness score for one item, clamped to ``[0, 1000]``."""
    score = (
        400
        + 4 * record["prio"]
        - 20 * record["depth"]
        - record["age"] // 36000
    )
    if score < SCORE_MIN:
        return SCORE_MIN
    if score > SCORE_MAX:
        return SCORE_MAX
    return int(score)


def feeds(record, tgt):
    """True when the item fits the target's depth and weight limits."""
    return record["depth"] <= tgt["depth"] and record["weight"] <= tgt["weight"]


def canonical_key(record):
    """Stable total ordering key for accepted records."""
    return tuple(record[field] for field in _CANON_KEY)


def _build_postings(records):
    """File every record under the waves that accept it, best first."""
    by_id = {record["id"]: record for record in records}
    postings = {tgt["name"]: [] for tgt in WAVES}
    for record in records:
        for tgt in WAVES:
            if feeds(record, tgt):
                postings[tgt["name"]].append(record["id"])
    for name, ids in postings.items():
        ids.sort(
            key=lambda item_id: (
                -score_of(by_id[item_id]),
                by_id[item_id]["link"],
                item_id,
            )
        )
    return postings


def _structure(records, postings):
    return {
        "records": list(records),
        "waves": [dict(tgt) for tgt in WAVES],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every item under each target that accepts it.

    Records are canonicalized into a deterministic total order and given ids
    ``0..n-1`` in that order, so the same batch builds the same index
    regardless of intake order.  One unit is charged per accepted item.
    """
    meter = meter if meter is not None else Meter()
    ordered = sorted(records, key=canonical_key)
    for position, record in enumerate(ordered):
        record["id"] = position
        meter.charge(1)
    postings = _build_postings(ordered)
    return _structure(ordered, postings)


# --------------------------------------------------------------------------- #
# Compact deterministic binary serialization
# --------------------------------------------------------------------------- #


def _encode_varint(value):
    chunks = bytearray()
    while value >= 0x80:
        chunks.append((value & 0x7F) | 0x80)
        value >>= 7
    chunks.append(value)
    return bytes(chunks)


def _decode_varint(data, offset):
    value = 0
    shift = 0
    while True:
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return value, offset
        shift += 7


class _BitWriter:
    """Append little-endian bit fields to a byte stream."""

    __slots__ = ("buf", "cur", "nbits")

    def __init__(self):
        self.buf = bytearray()
        self.cur = 0
        self.nbits = 0

    def write(self, value, width):
        self.cur |= int(value) << self.nbits
        self.nbits += width
        while self.nbits >= 8:
            self.buf.append(self.cur & 0xFF)
            self.cur >>= 8
            self.nbits -= 8

    def finish(self):
        if self.nbits:
            self.buf.append(self.cur & 0xFF)
            self.cur = 0
            self.nbits = 0
        return bytes(self.buf)


class _BitReader:
    """Read little-endian bit fields from a byte stream."""

    __slots__ = ("data", "pos", "cur", "nbits")

    def __init__(self, data, start=0):
        self.data = data
        self.pos = start
        self.cur = 0
        self.nbits = 0

    def read(self, width):
        value = 0
        shift = 0
        remaining = width
        while remaining:
            if self.nbits == 0:
                self.cur = self.data[self.pos]
                self.pos += 1
                self.nbits = 8
            take = min(self.nbits, remaining)
            value |= (self.cur & ((1 << take) - 1)) << shift
            self.cur >>= take
            self.nbits -= take
            shift += take
            remaining -= take
        return value


def _write_record(writer, record):
    link = record["link"]
    writer.write(ord(link[0]) - ord("a"), _WIDTH_LETTER)
    suffix = link[1:]
    writer.write(len(suffix), _WIDTH_SUFFIX_LEN)
    for char in suffix:
        writer.write(_SUFFIX_CODE[char], _WIDTH_SUFFIX_CHAR)
    writer.write(_CLASS_ID[record["class"]], _WIDTH_CLASS)
    writer.write(record["depth"], _WIDTH_DEPTH)
    writer.write(record["weight"] - 1, _WIDTH_WEIGHT)
    writer.write(record["prio"], _WIDTH_PRIO)
    writer.write(record["age"], _WIDTH_AGE)


def _read_record(reader, position):
    letter_index = reader.read(_WIDTH_LETTER)
    suffix_len = reader.read(_WIDTH_SUFFIX_LEN)
    suffix_chars = []
    for _ in range(suffix_len):
        suffix_chars.append(_SUFFIX_ALPHABET[reader.read(_WIDTH_SUFFIX_CHAR)])
    kind_id = reader.read(_WIDTH_CLASS)
    depth = reader.read(_WIDTH_DEPTH)
    weight = reader.read(_WIDTH_WEIGHT) + 1
    prio = reader.read(_WIDTH_PRIO)
    age = reader.read(_WIDTH_AGE)
    return {
        "id": position,
        "link": chr(ord("a") + letter_index) + "".join(suffix_chars),
        "class": _CLASS_NAME[kind_id],
        "depth": depth,
        "weight": weight,
        "prio": prio,
        "age": age,
    }


def serialize(index):
    """Write the index out as deterministic, self-describing bytes."""
    records = index["records"]
    out = bytearray()
    out += _MAGIC
    out.append(_FORMAT_VERSION)
    out += _encode_varint(len(records))
    writer = _BitWriter()
    for record in records:
        _write_record(writer, record)
    out += writer.finish()
    return bytes(out)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    if bytes(data[: len(_MAGIC)]) != _MAGIC:
        raise ValueError("unknown index payload")
    offset = len(_MAGIC)
    if data[offset:offset + 1] != bytes([_FORMAT_VERSION]):
        raise ValueError("unsupported index payload version")
    offset += 1
    count, offset = _decode_varint(data, offset)
    reader = _BitReader(data, offset)
    records = [_read_record(reader, position) for position in range(count)]
    postings = _build_postings(records)
    return _structure(records, postings)
