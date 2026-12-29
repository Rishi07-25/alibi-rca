"""Conservative reading of common table conventions."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from alibi.bundle import tables
from alibi.bundle.loader import _logfmt, load_bundle
from alibi.bundle.parse import get
from alibi.bundle.records import Bundle, MetricPoint, Signal
from alibi.config import load_config
from alibi.detect.freetext import resolve_free_text
from alibi.detect.stats import MetricIndex
from alibi.evidence import EvidenceStore
from alibi.gateway import LocalDirAdapter, ReadOnlyGateway
from alibi.investigate.lineage import Lineage
from alibi.timeutil import parse_ts


def test_table_short_named_month_date_and_invalid_value() -> None:
    rows = [({"day": "04-Apr-26", "value": "12"}, 2), ({"day": "31-Feb-26", "value": "13"}, 3)]
    converted = tables.zoned(rows)
    assert converted[0][0]["day"] == "2026-04-04"
    assert converted[1][0]["day"] == "31-Feb-26"
    assert tables.zoned([({"day": "04-05-26"}, 1)])[0][0]["day"] == "04-05-26"


def test_segment_totals_exclude_rates_but_keep_counts(tmp_path: Path) -> None:
    path = tmp_path / "figures.csv"
    path.write_text(
        "date,area,volume,success_pct\n"
        + "".join(f"2026-04-{d:02},north,{d * 10},90\n2026-04-{d:02},south,{d * 20},80\n" for d in range(1, 6))
    )
    bundle = load_bundle(ReadOnlyGateway(LocalDirAdapter(tmp_path)), "example")
    assert any(p.metric == "volume" and p.segment is None and p.value == 30 for p in bundle.metrics)
    assert not any(p.metric == "success_pct" and p.segment is None for p in bundle.metrics)
    assert {p.value for p in bundle.metrics if p.metric == "success_pct"} == {80, 90}


def test_key_value_log_requires_time_level_and_message() -> None:
    lines = 'ts=2026-04-04T10:00:00Z level=error app=collector msg="disk full" retries=3\n'
    [(record, line)] = _logfmt(lines)
    assert line == 1 and record["msg"] == "disk full" and record["app"] == "collector"
    assert not _logfmt('ts=2026-04-04T10:00:00Z setting=error message="example config"\n')
    assert not _logfmt("ts=2026-04-04T10:00:00Z level=info setting=enabled\n")


def test_time_field_zone_suffix_and_utc_preference() -> None:
    record = {"created_at_cet": "2026-04-04 10:00", "created_at_utc": "2026-04-04 09:00"}
    assert parse_ts(get(record, "created_at"))[0].hour == 9
    assert parse_ts(get({"created_at_cet": "2026-04-04 10:00"}, "created_at"))[0].hour == 9
    assert parse_ts(get({"created_at_cet": "2026-04-04T10:00:00+02:00"}, "created_at"))[0].hour == 8
    assert get({"not_after_iso": "2026-04-04T10:00:00Z"}, "not_after") == "2026-04-04T10:00:00Z"


def test_zoned_maintenance_window(tmp_path: Path) -> None:
    (tmp_path / "maintenance.json").write_text(
        '{"planned_start_cet":"2026-04-04 10:00", "planned_end_cet":"2026-04-04 11:00", "reason":"upgrade"}'
    )
    bundle = load_bundle(ReadOnlyGateway(LocalDirAdapter(tmp_path)), "example")
    assert len(bundle.maintenance) == 1
    assert bundle.maintenance[0].start.hour == 9 and bundle.maintenance[0].end.hour == 10
    assert bundle.maintenance[0].components == []


def test_time_suffix_does_not_match_unrelated_field() -> None:
    assert get({"created_at_example": "2026-04-04 10:00"}, "created_at") is None
    assert get({"description_utc": "some text"}, "description") is None


def test_multiple_change_sections_and_git_blocks(tmp_path: Path) -> None:
    (tmp_path / "updates.patch").write_text(
        "--- PR #41 | commit abc1234 | Merged: 2026-04-04 10:00 UTC | Author: Pat\n"
        "Title: Adjust buffer\n--- a/job.py\n+++ b/job.py\n+buffer = 4\n"
        "--- OPS-52 (def5678) | 2026-04-05 10:00 UTC\nTitle: Adjust timeout\n"
        "--- a/worker.py\n+++ b/worker.py\n+timeout = 8\n"
    )
    (tmp_path / "history.txt").write_text(
        "# export\ncommit 111aaaa\nAuthor: Pat\nDate: 2026-04-01 10:00 UTC\n\n    first change\n"
        "commit 222bbbb\nAuthor: Pat\nDate: 2026-04-02 10:00 UTC\n\n    second change\n"
    )
    bundle = load_bundle(ReadOnlyGateway(LocalDirAdapter(tmp_path)), "example")
    assert len(bundle.changes) == 4
    first = next(c for c in bundle.changes if "#41" in c.id)
    assert first.ts and "abc1234" in first.summary and first.files == ["job.py"] and first.author == "Pat"
    assert next(c for c in bundle.changes if c.id == "OPS-52").files == ["worker.py"]


def test_diff_headers_without_change_id_are_not_sections(tmp_path: Path) -> None:
    (tmp_path / "example.patch").write_text("--- a/job.py\n+++ b/job.py\n+updated 2026-04-04 10:00 UTC\n")
    bundle = load_bundle(ReadOnlyGateway(LocalDirAdapter(tmp_path)), "example")
    assert len(bundle.changes) == 1
    assert bundle.changes[0].ts is None


def test_unique_path_does_not_become_metric_component(tmp_path: Path) -> None:
    (tmp_path / "measurements.csv").write_text(
        "timestamp,source,service,metric,value\n"
        + "".join(f"2026-04-{day:02}T10:00:00Z,archive/{day},worker,records,{day}\n" for day in range(1, 6))
    )
    bundle = load_bundle(ReadOnlyGateway(LocalDirAdapter(tmp_path)), "example")
    assert len(bundle.metrics) == 5
    assert {p.component for p in bundle.metrics} == {"worker"}


def test_repeated_components_remain_distinct(tmp_path: Path) -> None:
    (tmp_path / "measurements.csv").write_text(
        "timestamp,component,metric,value\n"
        + "".join(f"2026-04-{day:02}T10:00:00Z,{part},records,{day}\n" for day in range(1, 4) for part in ("east", "west"))
    )
    bundle = load_bundle(ReadOnlyGateway(LocalDirAdapter(tmp_path)), "example")
    assert {p.component for p in bundle.metrics} == {"east", "west"}


def test_nested_notification_signal(tmp_path: Path) -> None:
    (tmp_path / "alert.json").write_text(
        '{"incident":{"title":"Low throughput", "details":{"triggered_at_utc":"2026-04-04 10:00",'
        '"metric":"delivered", "observed_value":3, "expected_range":"20-40"}}}'
    )
    bundle = load_bundle(ReadOnlyGateway(LocalDirAdapter(tmp_path)), "example")
    assert bundle.signal is not None
    assert bundle.signal.name == "Low throughput" and bundle.signal.metric == "delivered"
    assert bundle.signal.value == 3 and bundle.signal.observed_at.hour == 10


def test_nested_notification_without_measurement_is_not_metric(tmp_path: Path) -> None:
    (tmp_path / "alert.json").write_text('{"incident":{"title":"Routine notice", "details":"All is well"}}')
    bundle = load_bundle(ReadOnlyGateway(LocalDirAdapter(tmp_path)), "example")
    assert bundle.signal is not None and bundle.signal.kind != "metric"


def _resolve_message(last_value: float) -> Signal:
    at = datetime(2026, 4, 20, 10, tzinfo=UTC)
    points = [
        MetricPoint(f"figures#L{i}", at - timedelta(days=15 - i), "throughput", value, "worker")
        for i, value in enumerate([100.0] * 15 + [last_value])
    ]
    bundle = Bundle(name="example", metrics=points)
    signal = Signal("message#L1", "error_alert", at, at.isoformat(), message="Something looks wrong", free_text=True)
    return resolve_free_text(signal, bundle, MetricIndex(points, load_config().detect), Lineage.build([]), EvidenceStore())


def test_message_resolves_a_clearly_abnormal_figure() -> None:
    signal = _resolve_message(10.0)
    assert signal.kind == "metric" and signal.metric == "throughput" and signal.value == 10


def test_message_does_not_invent_an_abnormal_figure() -> None:
    assert _resolve_message(100.0).kind == "error_alert"


def test_zone_letters_that_the_database_only_has_as_numbers() -> None:
    from datetime import timedelta

    from alibi.clock import zone_named

    hours = {"ART": -3, "BRT": -3, "SGT": 8, "GST": 4, "NZDT": 13, "ACST": 9.5}
    for name, offset in hours.items():
        zone = zone_named(name)
        assert zone is not None and zone.utcoffset(None) == timedelta(hours=offset), name
    assert zone_named("ERR") is None and zone_named("API") is None


def _short_series(values: list[float]) -> tuple:
    from datetime import UTC, datetime, timedelta

    from alibi.bundle.records import MetricPoint
    from alibi.config import load_config
    from alibi.detect.stats import MetricIndex, SeriesKey

    t0 = datetime(2026, 5, 4, 6, tzinfo=UTC)
    points = [
        MetricPoint(f"m#{i}", t0 + timedelta(minutes=5 * i), "app_queue_size", v, "app", None) for i, v in enumerate(values)
    ]
    index = MetricIndex(points, load_config().detect)
    return index, SeriesKey("app_queue_size", "app", None), points[-1].ts


def test_a_dense_export_of_a_few_hours_can_show_a_break_but_never_a_false_alarm() -> None:
    from alibi.bundle.records import Bundle, Signal
    from alibi.config import load_config
    from alibi.detect.detector import detect
    from alibi.evidence import EvidenceStore
    from alibi.investigate.lineage import Lineage

    index, key, end = _short_series([10 + i % 3 for i in range(30)] + [90, 95, 99])
    base = index.baseline(key, end)
    assert base is not None and base.median == 11 and base.z(99) > 20
    assert abs(base.z(12.5)) < 3
    calm, key, end = _short_series([10 + i % 3 for i in range(33)])
    sig = Signal("a#r0", "metric", end, None, component="app", metric="app_queue_size", value=12)
    bundle = Bundle("x", signal=sig, metrics=calm.series(key))
    assert detect(bundle, calm, Lineage(), EvidenceStore(), load_config().detect).verdict == "insufficient_data"
    few, key, end = _short_series([10, 11, 12, 90])
    assert few.baseline(key, end) is None


def test_a_monitor_expression_finds_its_series_and_a_foreign_one_does_not() -> None:
    from alibi.bundle.records import Signal
    from alibi.detect.freetext import resolve_metric_expression
    from alibi.evidence import EvidenceStore

    index, key, end = _short_series([10 + i % 3 for i in range(30)] + [90, 95, 99])
    sig = Signal("a#r0", "metric", end, None, metric="avg(last_15m):shop.queue_size{env:prod}")
    assert key.metric == "app_queue_size"
    assert resolve_metric_expression(sig, index, EvidenceStore()).metric == "app_queue_size"
    other = Signal("a#r0", "metric", end, None, metric="SUM(net_total)")
    assert resolve_metric_expression(other, index, EvidenceStore()).metric == "SUM(net_total)"
