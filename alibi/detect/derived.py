"""Figures that no file contains but that a person would work out from the table in front of them.

* ``rows_loaded per rows_sent``: two columns that always went together and no longer do. This finds rows that are lost or
  doubled on a day when the volume itself looks normal.
* ``repeats of row_count``: a figure that was different every time and has now stopped moving, as when a load runs green
  but saves nothing.

They are only built when a report names no figure, and each point cites the row it was worked out from.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable

from alibi.bundle.records import MetricPoint

MAX_COLUMNS = 8
MIN_POINTS = 8
TIGHT = 0.02  # two columns go together when their ratio usually stays within this share of its median
APART = 0.04  # and they have come apart when it is off by more than this
LATE = 0.25  # only a break in the last part of the history is of interest
MIN_VOLUME = 0.1  # rows with less than this share of the usual volume say little about a ratio

Table = dict[str, dict[object, MetricPoint]]  # column -> time -> point


def derived_series(points: Iterable[MetricPoint]) -> list[MetricPoint]:
    tables: dict[tuple[str | None, str | None], Table] = {}
    for p in points:
        tables.setdefault((p.component, p.segment), {}).setdefault(p.metric, {})[p.ts] = p
    out: list[MetricPoint] = []
    for columns in tables.values():
        names = list(columns)[:MAX_COLUMNS]
        for i, first in enumerate(names):
            out += _repeats(list(columns[first].values()))
            for second in names[i + 1 :]:
                out += _ratio(columns[first], columns[second])
    return out


def _ratio(base: dict[object, MetricPoint], other: dict[object, MetricPoint]) -> list[MetricPoint]:
    both = [(base[t], other[t]) for t in base if t in other and base[t].value > 0]
    if len(both) < MIN_POINTS:
        return []
    enough = MIN_VOLUME * statistics.median(a.value for a, _ in both)
    both = [(a, b) for a, b in both if a.value >= enough]
    ratios = [b.value / a.value for a, b in both]
    usual = statistics.median(ratios)
    if usual <= 0 or statistics.median(abs(r - usual) for r in ratios) > TIGHT * usual:
        return []
    late = ratios[-max(2, int(len(ratios) * LATE)) :]
    if not any(abs(r - usual) > APART * usual for r in late):
        return []
    a0, b0 = both[0]
    name = f"{b0.metric} per {a0.metric}"
    return [MetricPoint(b.evidence_id, b.ts, name, r, b.component, b.segment) for (_, b), r in zip(both, ratios, strict=True)]


def _repeats(points: list[MetricPoint]) -> list[MetricPoint]:
    if len(points) < MIN_POINTS:
        return []
    points = sorted(points, key=lambda p: p.ts)
    counts = [0]
    for a, b in zip(points, points[1:], strict=False):
        counts.append(counts[-1] + 1 if a.value == b.value and b.value != 0 else 0)
    values = [p.value for p in points[: len(points) - counts[-1]]]
    if counts[-1] < 2 or len(set(values)) < 0.9 * len(values):  # rounded figures repeat by chance
        return []
    if sum(c > 0 for c in counts[: -counts[-1]]) > 0.05 * len(counts):
        return []
    name = f"repeats of {points[0].metric}"
    return [MetricPoint(p.evidence_id, p.ts, name, float(c), p.component, p.segment) for p, c in zip(points, counts, strict=True)]
