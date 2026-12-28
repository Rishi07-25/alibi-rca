"""Figures worked out from a table, and the weaker links between a change and a failure."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from alibi.bundle.records import MetricPoint
from alibi.config import load_config
from alibi.detect.derived import derived_series
from alibi.detect.stats import MetricIndex, SeriesKey
from alibi.investigate import links

START = datetime(2026, 3, 1)


def _points(metric: str, values: list[float], segment: str | None = None) -> list[MetricPoint]:
    return [
        MetricPoint(f"f.csv#{metric}{segment}{i}", START + timedelta(days=i), metric, v, "ledger", segment)
        for i, v in enumerate(values)
    ]


SENT = [1000.0, 1100, 950, 1020, 1210, 990, 1005, 1075, 1150, 1030, 980, 1060]


def _named(points: list[MetricPoint], prefix: str) -> list[MetricPoint]:
    return [p for p in derived_series(points) if p.metric.startswith(prefix)]


def test_ratio_of_columns_that_always_agreed_and_no_longer_do() -> None:
    loaded = [*SENT[:-1], SENT[-1] * 0.7]
    out = [p for p in derived_series(_points("sent", SENT) + _points("loaded", loaded)) if " per " in p.metric]
    assert {p.metric for p in out} == {"loaded per sent"}
    assert out[-1].value == pytest.approx(0.7) and out[0].value == pytest.approx(1.0)
    assert out[-1].evidence_id.startswith("f.csv#loaded")  # each figure cites the row it came from


@pytest.mark.parametrize(
    "loaded",
    [
        SENT,  # still agree
        [v * (1 + 0.3 * (i % 3)) for i, v in enumerate(SENT)],  # never agreed
        [SENT[0] * 0.5, *SENT[1:]],  # came apart long ago only
    ],
)
def test_no_ratio_without_a_recent_break_in_an_agreement(loaded: list[float]) -> None:
    assert not [p for p in derived_series(_points("sent", SENT) + _points("loaded", loaded)) if " per " in p.metric]


def test_ratio_needs_enough_history() -> None:
    short = _points("sent", SENT[:6]) + _points("loaded", [*SENT[:5], 1.0])
    assert derived_series(short) == []


def test_a_figure_that_stopped_moving_counts_its_repeats() -> None:
    stuck = [*SENT[:-3], 777.0, 777.0, 777.0]
    out = _named(_points("saved", stuck), "repeats of ")
    assert [p.value for p in out][-4:] == [0.0, 0.0, 1.0, 2.0]


@pytest.mark.parametrize(
    "values",
    [
        SENT,
        [*SENT[:-3], 0.0, 0.0, 0.0],  # zero is visible as it is
        [5.0, 6.0, 5.0, 6.0, 5.0, 6.0, 5.0, 6.0, 7.0, 9.0, 9.0, 9.0],  # rounded figures repeat by chance
    ],
)
def test_no_repeat_series(values: list[float]) -> None:
    assert _named(_points("saved", values), "repeats of ") == []


@pytest.mark.parametrize(
    ("hours", "fits"), [(1.0, True), (-5.5, False), (-6.1, True), (0.1, False), (20.0, False), (None, False)]
)
def test_a_clock_effect_needs_a_whole_hour(hours: float | None, fits: bool) -> None:
    found = links.clock_effect("moved the cron schedule to Europe/Madrid", hours)
    assert (found is not None) == fits


def test_a_change_without_a_schedule_has_no_clock_effect() -> None:
    assert links.clock_effect("raise the worker memory", 1.0) is None


def test_the_part_of_a_total_that_made_the_move() -> None:
    north = [100.0 + i % 3 for i in range(12)]
    south = [100.0 + i % 3 for i in range(11)] + [10.0]
    total = [a + b for a, b in zip(north, south, strict=True)]
    points = _points("orders", total) + _points("orders", north, "north-hub") + _points("orders", south, "south-hub")
    index = MetricIndex(points, load_config().detect)
    key = SeriesKey("orders", "ledger", None)
    part = links.main_part(index, key, START + timedelta(days=11))
    assert part is not None
    name, share, evidence = part
    assert name == "south-hub" and share >= 0.9 and evidence == "f.csv#orderssouth-hub11"
    assert links.main_part(index, SeriesKey("orders", "ledger", "north-hub"), START + timedelta(days=11)) is None


@pytest.mark.parametrize(
    ("text", "segment", "found"),
    [
        ("new parser for the south-hub feed", "south-hub / express", "south-hub"),
        ("new parser for SOUTH-HUB", "south-hub", "south-hub"),
        ("new parser for southern hubs", "south", None),
        ("bumped to 2024", "2024", None),
        ("the eu rollout", "eu", None),
    ],
)
def test_names_part(text: str, segment: str, found: str | None) -> None:
    assert links.names_part(text, segment) == found


def _diff(*lines: str, name: str = "q.sql") -> str:
    return "\n".join([f"--- a/{name}", f"+++ b/{name}", "@@ -1 +1 @@", *lines])


@pytest.mark.parametrize(
    ("diff", "direction", "word"),
    [
        (_diff("+WHERE status = 'paid'"), "drop", "adds"),
        (_diff("-WHERE status = 'paid'"), "rise", "removes"),
        (_diff("+LEFT JOIN fees f USING (id)"), "rise", "adds"),
        (_diff("-LEFT JOIN fees f USING (id)"), "drop", "removes"),
    ],
)
def test_sql_that_can_do_what_the_figure_did(diff: str, direction: str, word: str) -> None:
    found = links.sql_effect(diff, direction)
    assert found is not None and f"the change {word} " in found


@pytest.mark.parametrize(
    ("diff", "direction"),
    [
        (_diff("+WHERE status = 'paid'"), "rise"),
        (_diff("+WHERE status = 'paid'"), None),
        (_diff("-WHERE state = 'paid'", "+WHERE status = 'paid'"), "drop"),  # a rename, not a new condition
        (_diff("+-- where status = 'paid'"), "drop"),
        (_diff("+where = 1", name="job.py"), "drop"),
    ],
)
def test_sql_that_cannot_explain_it(diff: str, direction: str | None) -> None:
    assert links.sql_effect(diff, direction) is None
