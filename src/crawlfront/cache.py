"""Bounded store for assembled request results.

A result is cached under the full request identity
``(wave, min_score, limit)``: two requests that differ in the floor or the
limit ask different questions and must never share an answer.

When the store is full the oldest resident is evicted (FIFO), so admission is
fully deterministic and needs no randomness.  Capacity zero admits nothing.
Values are copied on the way in and on the way out, so a caller mutating the
list (or hit dicts) it was handed cannot poison later answers.
"""

from __future__ import annotations

import copy


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = int(capacity)
        self._data = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        return (spec["wave"], spec["min_score"], spec["limit"])

    def get(self, spec):
        key = self.key_of(spec)
        if key in self._data:
            self.hits += 1
            return copy.deepcopy(self._data[key])
        self.misses += 1
        return None

    def put(self, spec, value):
        key = self.key_of(spec)
        if key not in self._data and len(self._data) >= self.capacity:
            if self.capacity <= 0:
                return
            # FIFO eviction of the oldest resident: dicts keep insertion
            # order, so the first key is the earliest admitted.
            oldest = next(iter(self._data))
            del self._data[oldest]
        self._data[key] = copy.deepcopy(value)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data)
