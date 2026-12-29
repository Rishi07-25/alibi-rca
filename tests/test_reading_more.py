"""Conservative reading of common table conventions."""

from pathlib import Path

from alibi.bundle import tables
from alibi.bundle.loader import _logfmt, load_bundle
from alibi.gateway import LocalDirAdapter, ReadOnlyGateway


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
