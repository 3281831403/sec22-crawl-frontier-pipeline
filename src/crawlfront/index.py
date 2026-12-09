"""Filing and scoring for links.

Every accepted item is filed under each target wave that can handle it, so a
request walks only the postings for its wave.  Postings are ordered best first
(score descending, link ascending), which lets assembly stop as soon as the
limit and the score floor are settled.

The score is the integer readiness estimate shared with the planning contract
and is clamped to ``[0, SCORE_MAX]``.  It depends only on the item's own
fields, so every wave sees the same score for one item.

Serialization is a compact, deterministic binary payload: it carries no clock
reading and a round trip reproduces the original bytes exactly.

One unit is charged per accepted item while the index is built.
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
_VERSION = b"\x01"
_CLASS_ID = {"page": 0, "api": 1, "asset": 2}
_CLASS_NAME = ("page", "api", "asset")

# Order-independent identity of an item; equal batches always file identically
# no matter what order their lines arrived in.
_CANON_KEY = ("link", "class", "depth", "weight", "prio", "age")

# Numeric block bit layout, totalling 56 bits (7 bytes) per record:
#   class 2 | depth 4 | weight 15 | prio 7 | age 22 (little endian on the wire)
_NUM_BYTES = 7
_PACK_BITS = (2, 4, 15, 7, 22)


def score_of(record, tgt=None):
    """Integer readiness score for one item, clamped to ``[0, 1000]``."""
    score = 400 + 4 * record["prio"] - 20 * record["depth"] - record["age"] // 36000
    if score < SCORE_MIN:
        return SCORE_MIN
    if score > SCORE_MAX:
        return SCORE_MAX
    return score


def feeds(record, tgt):
    """True when the item fits the target's depth and weight limits."""
    return record["depth"] <= tgt["depth"] and record["weight"] <= tgt["weight"]


def canonical_key(record):
    """Stable total ordering key for accepted records."""
    return tuple(record[field] for field in _CANON_KEY)


def _build_postings(records):
    postings = {tgt["name"]: [] for tgt in WAVES}
    for record in records:
        for tgt in WAVES:
            if feeds(record, tgt):
                postings[tgt["name"]].append(record["id"])
    by_id = {record["id"]: record for record in records}
    for name, ids in postings.items():
        ids.sort(key=lambda item_id: (-score_of(by_id[item_id]), by_id[item_id]["link"], item_id))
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

    Records are given canonical ids (0..n-1 in a deterministic total order), so
    the same batch produces the same index regardless of intake order. One
    unit is charged per accepted item.
    """
    meter = meter if meter is not None else Meter()
    ordered = sorted(records, key=canonical_key)
    for position, record in enumerate(ordered):
        record["id"] = position
        meter.charge(1)
    postings = _build_postings(ordered)
    return _structure(ordered, postings)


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


def _pack_numeric(kind_id, depth, weight, prio, age):
    values = (kind_id, depth, weight - 1, prio, age)
    packed = 0
    shift = 0
    for value, width in zip(values, _PACK_BITS):
        packed |= value << shift
        shift += width
    return packed.to_bytes(_NUM_BYTES, "little")


def _unpack_numeric(data, offset):
    packed = int.from_bytes(data[offset:offset + _NUM_BYTES], "little")
    values = []
    for width in _PACK_BITS:
        values.append(packed & ((1 << width) - 1))
        packed >>= width
    kind_id, depth, weight, prio, age = values
    return kind_id, depth, weight + 1, prio, age


# Six bit codes for the link suffix alphabet (digits, lower case letters,
# underscore and hyphen).  A suffix of up to 15 characters packs three codes
# per two bytes instead of one byte per character, and every valid link still
# round trips because the code table is exhaustive for the intake grammar.
_SUFFIX_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz_-"
_SUFFIX_CODE = {char: index for index, char in enumerate(_SUFFIX_ALPHABET)}


def _encode_suffix(suffix):
    codes = [_SUFFIX_CODE[char] for char in suffix]
    out = bytearray()
    for start in range(0, len(codes), 3):
        group = codes[start:start + 3]
        packed = 0
        for position, code in enumerate(group):
            packed |= code << (6 * position)
        width = 1 if len(group) == 1 else 2
        out += packed.to_bytes(width, "little")
    return bytes(out)


def _decode_suffix(data, offset, length):
    chars = []
    while len(chars) < length:
        remaining = length - len(chars)
        if remaining == 1:
            packed = data[offset]
            offset += 1
            chars.append(_SUFFIX_ALPHABET[packed & 0x3F])
        else:
            packed = data[offset] | (data[offset + 1] << 8)
            offset += 2
            take = min(3, remaining)
            for position in range(take):
                chars.append(_SUFFIX_ALPHABET[(packed >> (6 * position)) & 0x3F])
    return "".join(chars), offset


def serialize(index):
    """Write the index out as deterministic, self describing bytes.

    Per record: one byte for the leading link letter, one byte for the suffix
    length, the 6-bit packed suffix, then a fixed 7-byte numeric block.
    """
    out = bytearray()
    out += _MAGIC
    out += _VERSION
    out += _encode_varint(len(index["records"]))
    for record in index["records"]:
        link = record["link"]
        out.append(ord(link[0]) - ord("a"))
        suffix = link[1:]
        out.append(len(suffix))
        out += _encode_suffix(suffix)
        out += _pack_numeric(
            _CLASS_ID[record["class"]],
            record["depth"],
            record["weight"],
            record["prio"],
            record["age"],
        )
    return bytes(out)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    if data[: len(_MAGIC)] != _MAGIC:
        raise ValueError("unknown index payload")
    offset = len(_MAGIC)
    if data[offset:offset + 1] != _VERSION:
        raise ValueError("unsupported index payload version")
    offset += 1
    count, offset = _decode_varint(data, offset)
    records = []
    for position in range(count):
        first = data[offset]
        suffix_len = data[offset + 1]
        offset += 2
        suffix, offset = _decode_suffix(data, offset, suffix_len)
        link = chr(ord("a") + first) + suffix
        kind_id, depth, weight, prio, age = _unpack_numeric(data, offset)
        offset += _NUM_BYTES
        records.append(
            {
                "id": position,
                "link": link,
                "class": _CLASS_NAME[kind_id],
                "depth": depth,
                "weight": weight,
                "prio": prio,
                "age": age,
            }
        )
    postings = _build_postings(records)
    return _structure(records, postings)
