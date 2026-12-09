"""Public checks for the sec22-crawl-frontier-pipeline pipeline.

The batch below is generated deterministically so a failure is reproducible.
Nothing here measures a budget; it pins the contract the counted targets are
built on: what a batch reports about itself, what a hit looks like, how the
score floor narrows a result, that the payload round-trips and that the summary
carries the documented fields.
"""

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from crawlfront import cache, index, pipeline, query  # noqa: E402

DEPTHS = (0, 1, 2, 3, 5, 8, 12)
WEIGHTS = (128, 512, 1024, 2048, 4096, 8192, 20000)
PRIORITIES = (0, 10, 25, 40, 55, 70, 85, 100)
AGES = (0, 3600, 86400, 604800, 2592000)
KINDS = ('page', 'api', 'asset')
CODECS = KINDS
LAYOUTS = KINDS
TIERS = KINDS
LANGS = KINDS

FLOORS = (300, 450, 600, 750)
TIGHT_FLOORS = (0, 150, 300, 450, 600, 750, 850, 900, 950, 1000)
LIMITS = (3, 5, 8, 12)

WAVES = index.WAVES
WAVE_BY_NAME = index.WAVE_BY_NAME

_LINK = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,7}\Z")


def make_lines(seed, n):
    """Deterministic batch of well formed manifest lines."""
    rng = random.Random(seed)
    lines = []
    for position in range(n):
        name = rng.choice(KINDS)
        if rng.random() < 0.18:
            name = name.upper()
        lines.append(
            "l%04d|%s|%d|%d|%d|%d"
            % (
                position + 1,
                name,
                rng.choice(DEPTHS),
                rng.choice(WEIGHTS),
                rng.choice(PRIORITIES),
                rng.choice(AGES),
            )
        )
    return lines


def bad_lines():
    """Twenty malformed manifest lines covering the rejection reasons."""
    return ['not-a-manifest-line', 'l0001|page|2|512|40', 'l0001|page|2|512|40|3600|extra', 'zzlink|page|2|512|40', '', 'L0001|page|2|512|40|3600', '0001|page|2|512|40|3600', 'l|page|2|512|40|3600', 'l0001|crawl|2|512|40|3600', 'l0001||2|512|40|3600', 'l0001|page|13|512|40|3600', 'l0001|page|-1|512|40|3600', 'l0001|page|x|512|40|3600', 'l0001|page|2|0|40|3600', 'l0001|page|2|20001|40|3600', 'l0001|page|2|abc|40|3600', 'l0001|page|2|512|101|3600', 'l0001|page|2|512|-3|3600', 'l0001|page|2|512|40|2592001', 'l0001|page|2|512|40|x']


def malformed_six():
    """One malformed line per rejection reason."""
    return ['not-a-manifest-line', 'ZZ0001|page|2|512|40|3600', 'l0002|crawl|2|512|40|3600', 'l0003|page|13|512|40|3600', 'l0004|page|2|0|40|3600', 'l0005|page|2|512|101|3600']


def boundary_lines():
    """Accepted lines sitting exactly on the range boundaries."""
    return ['e001|page|0|1|0|0', 'e002|api|12|20000|100|2592000']


def edge_lines():
    """Duplicate keys and out of range values around the edges."""
    return ['duplink|page|2|512|40|3600', 'duplink|page|2|512|40|3600', 'duplink|api|5|2048|55|86400', 'edgelink|asset|12|20000|100|2592000', 'edgelink01|asset|2|512|-1|3600', 'edgelink02|asset|2|512|101|3600', 'edgelink03|asset|2|0|40|3600', 'edgelink04|asset|2|512|40|2592001']


def batch_with_rejects(seed, total, bad):
    """A batch of ``total`` lines that carries ``bad`` malformed lines."""
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    noisy = bad_lines() * (bad // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    clips = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 6:
            continue
        link, name, depth_text, weight_text, prio_text, age_text = parts
        if not _LINK.match(link):
            continue
        name = name.lower()
        if name not in (("page", "api", "asset")):
            continue
        if not _DIGITS.match(depth_text) or not _DIGITS.match(weight_text):
            continue
        if not _DIGITS.match(prio_text) or not _DIGITS.match(age_text):
            continue
        depth, weight = int(depth_text), int(weight_text)
        prio, age = int(prio_text), int(age_text)
        if not (0 <= depth <= 12):
            continue
        if not (1 <= weight <= 20000):
            continue
        if not (0 <= prio <= 100):
            continue
        if not (0 <= age <= 2592000):
            continue
        clips.append(
            {
                "id": len(clips),
                "link": link,
                "class": name,
                "depth": depth,
                "weight": weight,
                "prio": prio,
                "age": age,
            }
        )
    return clips


def reference_score(clip, tgt):
    """Independent score model, shared with no implementation code."""
    score = (400 + 4 * clip["prio"] - 20 * clip["depth"] - clip["age"] // 36000)
    if score < 0:
        return 0
    if score > 1000:
        return 1000
    return int(score)


def reference_hits(clips, spec):
    """Independent answer for one request, used as ground truth."""
    tgt = WAVE_BY_NAME[spec["wave"]]
    rows = []
    for clip in clips:
        if not (clip["depth"] <= tgt["depth"] and clip["weight"] <= tgt["weight"]):
            continue
        score = reference_score(clip, tgt)
        if score < spec["min_score"]:
            continue
        rows.append((score, clip))
    rows.sort(key=lambda pair: (-pair[0], pair[1]["link"]))
    return [
        {
            "id": clip["link"],
            "wave": tgt["name"],
            "quality": score,
            "prio": clip["prio"],
        }
        for score, clip in rows[: spec["limit"]]
    ]


def make_requests(seed, n, limit=None):
    """Deterministic requests: target, score floor and limit."""
    rng = random.Random(seed)
    floors = FLOORS if limit is None else TIGHT_FLOORS
    requests = []
    seen = set()
    attempts = 0
    while len(requests) < n:
        attempts += 1
        if attempts > 20000:
            raise ValueError("cannot build %d distinct requests" % n)
        spec = {
            "wave": rng.choice([tgt["name"] for tgt in WAVES]),
            "min_score": rng.choice(floors),
            "limit": limit if limit is not None else rng.choice(LIMITS),
        }
        key = (spec["wave"], spec["min_score"], spec["limit"])
        if key in seen:
            continue
        seen.add(key)
        requests.append(spec)
    return requests


def expected_placements(clips):
    """How many item/target placements a correct build files."""
    total = 0
    for clip in clips:
        for tgt in WAVES:
            if (clip["depth"] <= tgt["depth"] and clip["weight"] <= tgt["weight"]):
                total += 1
    return total


def top_kinds(clips, top=3):
    """Busiest kinds, count first and name as the tie breaker."""
    counts = {}
    for clip in clips:
        name = clip["class"]
        counts[name] = counts.get(name, 0) + 1
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:top]
    return [[name, count] for name, count in ranked]


def f1(got, want):
    """Identity level F1 between two answer lists."""
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


def test_batch_counts_clean_and_malformed():
    lines = make_lines(11, 40) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["links"] == 40
    assert report["rejected"] == len(bad_lines())
    assert report["total"] == len(lines)
    assert sum(report["reject_reasons"].values()) == len(bad_lines())


def test_request_shape_and_order():
    lines = make_lines(12, 60)
    state = pipeline.build(lines)
    spec = {"wave": "w_open", "min_score": 0, "limit": 5}
    answer = pipeline.plan(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    assert isinstance(hits, list) and len(hits) == 5
    for hit in hits:
        assert set(hit) == {"id", "wave", "quality", "prio"}
        assert isinstance(hit["id"], str)
        assert hit["wave"] == "w_open"
        assert isinstance(hit["quality"], int) and not isinstance(hit["quality"], bool)
        assert isinstance(hit["prio"], int) and not isinstance(hit["prio"], bool)
    order = [(-hit["quality"], hit["id"]) for hit in hits]
    assert order == sorted(order)


def test_score_floor_narrows_result():
    lines = make_lines(13, 80)
    clips = parse_reference(lines)
    state = pipeline.build(lines)
    for spec in (
        {"wave": "w_near", "min_score": 450, "limit": 4},
        {"wave": "w_mid", "min_score": 600, "limit": 3},
        {"wave": "w_deep", "min_score": 450, "limit": 6},
    ):
        got = ids(pipeline.plan(state, spec)["hits"])
        want = ids(reference_hits(clips, spec))
        assert got == want, spec


def test_serialized_payload_roundtrips():
    lines = make_lines(14, 60) + bad_lines()
    clips = parse_reference(lines)
    state = pipeline.build(lines)
    data = index.serialize(state["index"])
    assert isinstance(data, bytes) and data
    restored = index.deserialize(data)
    assert index.serialize(restored) == data
    for spec in (
        {"wave": "w_mid", "min_score": 450, "limit": 4},
        {"wave": "w_deep", "min_score": 600, "limit": 2},
    ):
        from_copy = query.run(restored, cache.Cache(8), spec)
        assert ids(from_copy) == ids(reference_hits(clips, spec)), spec


def test_summary_schema_and_rendered_text():
    lines = make_lines(15, 50)
    state = pipeline.build(lines)
    assert pipeline.plan(state, {"wave": "w_near", "min_score": 450, "limit": 3})["ok"] is True
    report = pipeline.summarize(state)
    expected = {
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
    }
    assert set(report) == expected
    assert report["version"] == "1"
    assert report["requests"] == 1
    assert report["links"] == 50
    rendered = pipeline.text(state)
    parsed = json.loads(rendered)
    assert parsed == report
    assert parsed["top_classes"]
    for entry in parsed["top_classes"]:
        assert isinstance(entry, list) and len(entry) == 2
        assert isinstance(entry[0], str) and isinstance(entry[1], int)
