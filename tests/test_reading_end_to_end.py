"""Small hand-made bundles, read by the loader and investigated without a model."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from alibi.agent import Options
from alibi.api import investigate
from alibi.bundle.loader import load_bundle
from alibi.config import load_config
from alibi.gateway import LocalDirAdapter, ReadOnlyGateway
from alibi.report.package import Package


def _write(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "bundle"
    root.mkdir()
    for name, text in files.items():
        (root / name).write_text(text)
    return root


def _investigate(tmp_path: Path, files: dict[str, str]) -> Package:
    return investigate(_write(tmp_path, files), tmp_path / "out", Options(config=load_config()))


def _load(tmp_path: Path, files: dict[str, str]):
    return load_bundle(ReadOnlyGateway(LocalDirAdapter(_write(tmp_path, files))), "b")


# --- a calendar of marked days --------------------------------------------------------------------------------

CLOSED = (date(2026, 1, 14), date(2026, 2, 5), date(2026, 3, 6))  # a Wednesday, a Thursday and a Friday


def _daily() -> dict[str, str]:
    rows = ["date,metric,component,value"]
    day = date(2026, 1, 1)
    while day <= CLOSED[-1]:
        value = 100 + day.day % 3 if day in CLOSED else 1000 + (day.day % 5) * 4
        rows.append(f"{day},parcels_booked,booking,{value}")
        day += timedelta(days=1)
    signal = {
        "kind": "metric",
        "metric": "parcels_booked",
        "component": "booking",
        "value": 100,
        "observed_at": f"{CLOSED[-1]}T23:00:00Z",
    }
    return {"metrics.csv": "\n".join(rows) + "\n", "signal.json": json.dumps(signal)}


def test_a_marked_day_like_the_earlier_marked_days_is_a_false_alarm(tmp_path: Path) -> None:
    calendar = "date,kind\n" + "".join(f"{d},depot closed\n" for d in CLOSED)
    pkg = _investigate(tmp_path, _daily() | {"closing_calendar.csv": calendar})
    assert pkg.verdict == "false_alarm"
    assert "depot closed" in pkg.verdict_reason
    assert any(e.startswith("closing_calendar.csv") for e in pkg.verdict_evidence)
    assert pkg.root_cause is None


def test_the_same_low_day_without_a_calendar_is_an_incident(tmp_path: Path) -> None:
    assert _investigate(tmp_path, _daily()).verdict == "incident"


# --- the zone of a house --------------------------------------------------------------------------------------


def test_bare_times_are_read_in_the_zone_that_another_file_names(tmp_path: Path) -> None:
    files = {
        "schedule.yaml": "nightly:\n  timezone: Europe/Madrid\n",
        "app.log": "2026-03-04 10:00:00 INFO loader started\n2026-03-04 10:05:00 ERROR loader stopped\n",
    }
    bundle = _load(tmp_path, files)
    assert [ln.ts.astimezone(UTC).hour for ln in bundle.logs if ln.ts] == [9, 9]
    assert bundle.local_time_sources["app.log"] == "Europe/Madrid"


def test_without_a_named_zone_bare_times_stay_as_utc(tmp_path: Path) -> None:
    bundle = _load(tmp_path, {"app.log": "2026-03-04 10:00:00 INFO loader started\n"})
    assert [ln.ts.astimezone(UTC).hour for ln in bundle.logs if ln.ts] == [10]
    assert not bundle.local_time_sources


# --- which changes can be blamed ------------------------------------------------------------------------------

START = datetime(2026, 3, 1, tzinfo=UTC)
BROKE = 24 * 12  # hours after the start: the baseline needs eight days of the same hour


def _hourly_drop(changes: list[dict[str, str]]) -> dict[str, str]:
    rows = ["timestamp,metric,component,value"]
    for h in range(BROKE + 5):
        value = 200 + h % 4 if h >= BROKE else 1000 + h % 7
        rows.append(f"{(START + timedelta(hours=h)).isoformat()},parcels_booked,booking,{value}")
    signal = {
        "kind": "metric",
        "metric": "parcels_booked",
        "component": "booking",
        "value": 200,
        "observed_at": (START + timedelta(hours=BROKE + 4)).isoformat(),
    }
    return {"metrics.csv": "\n".join(rows) + "\n", "signal.json": json.dumps(signal), "changes.json": json.dumps(changes)}


def _change(ident: str, summary: str) -> dict[str, str]:
    at = (START + timedelta(hours=BROKE, minutes=-20)).isoformat()
    return {"id": ident, "timestamp": at, "component": ident.lower(), "summary": summary}


def test_one_change_without_lineage_is_never_more_than_suspected(tmp_path: Path) -> None:
    pkg = _investigate(tmp_path, _hourly_drop([_change("CHG-A", "raised the retry limit")]))
    assert pkg.verdict == "incident"
    assert pkg.confidence["level"] == "SUSPECTED"
    assert pkg.root_cause is not None and pkg.root_cause.suspect_id == "CHG-A"


def test_two_changes_that_nothing_tells_apart_name_no_root_cause(tmp_path: Path) -> None:
    changes = [_change("CHG-A", "raised the retry limit"), _change("CHG-B", "renamed a worker pool")]
    pkg = _investigate(tmp_path, _hourly_drop(changes))
    assert pkg.verdict == "incident"
    assert pkg.confidence["level"] == "UNKNOWN"
    assert pkg.root_cause is None
    assert "CHG-A" in pkg.confidence["rule"] and "CHG-B" in pkg.confidence["rule"]
    assert {"CHG-A", "CHG-B"} <= {s.id for s in pkg.suspects}


# --- which alert is the signal --------------------------------------------------------------------------------


def test_a_closed_alert_is_not_chosen_while_another_is_open(tmp_path: Path) -> None:
    alerts = [
        {"alert": "old noise", "component": "billing", "status": "resolved", "fired_at": "2026-03-04T08:00:00Z"},
        {"alert": "still ringing", "component": "booking", "status": "firing", "fired_at": "2026-03-04T09:00:00Z"},
    ]
    signal = _load(tmp_path, {"alerts.json": json.dumps(alerts)}).signal
    assert signal is not None and (signal.name, signal.component) == ("still ringing", "booking")


def test_a_closed_alert_is_used_when_it_is_all_there_is(tmp_path: Path) -> None:
    alerts = [
        {"alert": "later", "component": "booking", "status": "closed", "fired_at": "2026-03-04T09:00:00Z"},
        {"alert": "earlier", "component": "billing", "status": "closed", "fired_at": "2026-03-04T08:00:00Z"},
    ]
    signal = _load(tmp_path, {"alerts.json": json.dumps(alerts)}).signal
    assert signal is not None and signal.name == "earlier"
