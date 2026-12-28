"""Awkward or hostile inputs must not crash an investigation, drop evidence silently or make Alibi more certain."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from alibi.agent import Options
from alibi.api import investigate
from alibi.bundle.loader import load_bundle
from alibi.bundle.records import Bundle, RunRecord, Signal
from alibi.config import load_config
from alibi.detect.detector import Detection, _runs_for, detect
from alibi.detect.stats import MetricIndex
from alibi.diagnose.severity import assess_severity
from alibi.evidence import EvidenceStore
from alibi.gateway import LocalDirAdapter, ReadOnlyGateway
from alibi.investigate.lineage import Lineage
from alibi.remediate.adapt import infer_adapter
from alibi.remediate.patch import changed_lines, reverse_diff
from alibi.timeutil import parse_ts
from alibi.ui.server import Dashboard

NOW = datetime(2026, 10, 20, 12, tzinfo=UTC)


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _load(root: Path) -> Bundle:
    return load_bundle(ReadOnlyGateway(LocalDirAdapter(root)), root.name)


# --- patches -------------------------------------------------------------------------------------------------


def _git(repo: Path, *args: str, patch: str) -> None:
    done = subprocess.run(["git", *args], cwd=repo, input=patch, text=True, capture_output=True)
    assert done.returncode == 0, done.stderr


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
@pytest.mark.parametrize(
    ("before", "after", "hunk"),
    [
        (
            "SELECT a\n-- only paid rows\nFROM t\nWHERE paid\n",
            "SELECT a\nFROM t\nWHERE 1 = 1\n",
            "@@ -1,4 +1,3 @@\n SELECT a\n--- only paid rows\n FROM t\n-WHERE paid\n+WHERE 1 = 1\n",
        ),
        (  # a removed and an added line that look exactly like a file header
            "-- old\nx\ny\n",
            "++ new\nx\nz\n",
            "@@ -1,3 +1,3 @@\n--- old\n+++ new\n x\n-y\n+z\n",
        ),
        ("a\nb\n\n", "a\nc\n\n", "@@ -1,3 +1,3 @@\n a\n-b\n+c\n\n"),
    ],
)
def test_reverted_patch_keeps_every_line(tmp_path: Path, before: str, after: str, hunk: str) -> None:
    diff = f"diff --git a/q.sql b/q.sql\n--- a/q.sql\n+++ b/q.sql\n{hunk}-- \n2.39.0\n\n"
    back = reverse_diff(diff)
    assert back is not None
    (tmp_path / "q.sql").write_text(after)
    _git(tmp_path, "apply", "--check", patch=back)
    _git(tmp_path, "apply", patch=back)
    assert (tmp_path / "q.sql").read_text() == before


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
@pytest.mark.parametrize(
    ("diff", "now", "then"),
    [
        ("new file mode 100644\n--- /dev/null\n+++ b/q\n@@ -0,0 +1 @@\n+x\n", "x\n", None),
        ("deleted file mode 100644\n--- a/q\n+++ /dev/null\n@@ -1 +0,0 @@\n--- x\n", None, "-- x\n"),
    ],
)
def test_reverting_an_added_or_deleted_file(tmp_path: Path, diff: str, now: str | None, then: str | None) -> None:
    if now is not None:
        (tmp_path / "q").write_text(now)
    back = reverse_diff("diff --git a/q b/q\n" + diff)
    assert back is not None
    _git(tmp_path, "apply", patch=back)
    assert ((tmp_path / "q").read_text() if (tmp_path / "q").exists() else None) == then


def test_hand_made_counts_are_still_recounted_and_comment_lines_counted() -> None:
    diff = "--- a/f\n+++ b/f\n@@ -1,1 +1,1 @@\n a\n-b\n+c\n--- a/g\n+++ b/g\n@@ -1,9 +1,9 @@\n-d\n+e\n"
    back = reverse_diff(diff)
    assert back == "--- a/f\n+++ b/f\n@@ -1,2 +1,2 @@\n a\n-c\n+b\n--- a/g\n+++ b/g\n@@ -1,1 +1,1 @@\n-e\n+d\n"
    assert changed_lines("--- a/f\n+++ b/f\n@@ -1,1 +0,0 @@\n--- a comment\n") == 1


# --- input adapters ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("scale", [1, 1000])
def test_epoch_dates_in_seconds_or_milliseconds(scale: int) -> None:
    days = [datetime(2026, 10, d, 8, tzinfo=UTC) for d in range(1, 8)]
    before = "at\n" + "".join(f"{d:%Y-%m-%d %H:%M:%S}\n" for d in days)
    after = "at\n" + "".join(f"{int(d.timestamp()) * scale}\n" for d in days)
    adapter, note = infer_adapter("orders", before, after)
    assert adapter is not None, note
    assert f"* {1_000_000 // scale})" in adapter.sql


# --- timestamps ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "2026-10-01 10:00:00.123 +0530",
        "2026-10-01 10:00:00,123 +0530",
        "2026-10-01 10:00:00 +05:30",
        "2026/10/01 10:00:00.5 +0530",
        "01/10/2026 10:00:00,9+0530",
    ],
)
def test_offset_survives_a_fraction(text: str) -> None:
    dt, assumed = parse_ts(text)
    assert dt is not None and not assumed
    assert dt.replace(microsecond=0) == datetime(2026, 10, 1, 4, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    "value",
    [float("inf"), float("nan"), 1e300, 10**400, 99999999999999999999, "99999999999999999999", "0001-01-01T00:00:00+05:00"],
)
def test_impossible_times_are_not_timestamps(value: object) -> None:
    assert parse_ts(value) == (None, False)


def test_a_bad_epoch_keeps_the_rest_of_the_file(tmp_path: Path) -> None:
    rows = (
        '{"ts": Infinity, "level": "ERROR", "message": "a"}\n{"ts": "2026-10-01T00:00:00Z", "level": "ERROR", "message": "b"}\n'
    )
    bundle = _load(_write(tmp_path / "b", {"app_log.jsonl": rows}))
    assert [ln.message for ln in bundle.logs if ln.ts] == ["b"]


def test_deep_nesting_spoils_one_file_not_the_run(tmp_path: Path) -> None:
    deep = "[" * 100_000 + "]" * 100_000
    signal = {"metric": "m", "value": 1, "observed_at": 99999999999999999999}
    root = _write(tmp_path / "b", {"deep.json": deep, "deep.yaml": deep, "signal.json": json.dumps(signal)})
    bundle = _load(root)
    assert bundle.signal is not None and bundle.signal.observed_at is None
    assert all(any(p.startswith(f"{name}: malformed") for p in bundle.problems) for name in ("deep.json", "deep.yaml"))
    assert investigate(root, tmp_path / "out", Options(config=load_config())).verdict == "insufficient_data"


# --- dashboard -----------------------------------------------------------------------------------------------


def test_any_failure_while_answering_an_alert_frees_the_dashboard(tmp_path: Path, monkeypatch) -> None:
    said: list[tuple[str, object]] = []
    dash = Dashboard([], tmp_path, Options(load_config()), source="http://127.0.0.1:9/x", on_event=lambda *a: said.append(a))

    def broken(*args: object) -> None:
        raise KeyError("boom")

    monkeypatch.setattr("alibi.ui.server.HttpAdapter", lambda url: SimpleNamespace(name="live"))
    monkeypatch.setattr("alibi.ui.server.ReadOnlyGateway", lambda adapter: adapter)
    monkeypatch.setattr("alibi.ui.server.load_bundle", broken)
    try:
        dash._answer_alert(dash.source or "")
        assert dash._busy.acquire(blocking=False), "the turn was never given back"
        assert said and said[-1][0] == "problem" and "boom" in str(said[-1][1])
    finally:
        dash._httpd.server_close()


# --- detection -----------------------------------------------------------------------------------------------


def test_runs_with_and_without_a_start_time_can_be_ordered() -> None:
    runs = [RunRecord("r1", "load", NOW, None, "failed"), RunRecord("r2", "load", None, None, "failed")]
    assert [r.evidence_id for r in _runs_for("load", Bundle("b", runs=runs))] == ["r2", "r1"]


def _history(metric: str, component: str, usual: float) -> list[dict[str, object]]:
    return [
        {"ts": (NOW - timedelta(days=d)).isoformat(), "metric": metric, "component": component, "value": usual + d % 3}
        for d in range(15, -1, -1)
    ]


def _detect(root: Path) -> tuple[Detection, Bundle]:
    bundle = _load(root)
    cfg = load_config().detect
    graph = Lineage.build(bundle.lineage)
    return detect(bundle, MetricIndex(bundle.metrics, cfg), graph, EvidenceStore(), cfg), bundle


def _metric_bundle(root: Path, window: dict[str, object] | None) -> Path:
    history = _history("rows", "orders", 1000)
    history[-1]["value"] = 5
    signal = {"metric": "rows", "component": "orders", "value": 5, "observed_at": NOW.isoformat()}
    files = {"metrics.json": json.dumps(history), "signal.json": json.dumps(signal)}
    if window is not None:
        base = {"start": (NOW - timedelta(hours=1)).isoformat(), "end": (NOW + timedelta(hours=1)).isoformat()}
        files["maintenance.json"] = json.dumps([base | {"reason": "planned work"} | window])
    return _write(root, files)


@pytest.mark.parametrize(
    "window",
    [{}, {"scope": "all"}, {"components": ["*"]}, {"scope": "Platform"}, {"system": "orders"}, {"ticket": "T-1", "id": "7"}],
)
def test_a_window_that_covers_the_signal_dismisses_it(tmp_path: Path, window: dict[str, object]) -> None:
    assert _detect(_metric_bundle(tmp_path / "b", window))[0].verdict == "false_alarm"


@pytest.mark.parametrize(
    "window",
    [{"system": "billing_db"}, {"resource": "billing_db"}, {"asset": "billing_db"}, {"systems": ["billing_db"]}],
)
def test_a_window_on_something_else_dismisses_nothing(tmp_path: Path, window: dict[str, object]) -> None:
    assert _detect(_metric_bundle(tmp_path / "b", window))[0].verdict == "incident"


@pytest.mark.parametrize("window", [{"cluster_name": "east"}, {"applies": "billing"}, {"components": []}, {"service": ""}])
def test_a_window_with_an_unreadable_scope_dismisses_nothing(tmp_path: Path, window: dict[str, object]) -> None:
    detection, bundle = _detect(_metric_bundle(tmp_path / "b", window))
    assert detection.verdict == "incident"
    assert any("scope" in p for p in bundle.problems)


def test_an_unnamed_metric_is_not_guessed(tmp_path: Path) -> None:
    history = _history("cpu", "c", 50) + _history("rows", "c", 1000)
    signal = {"value": 5, "component": "c", "observed_at": NOW.isoformat()}
    root = _write(tmp_path / "b", {"metrics.json": json.dumps(history), "signal.json": json.dumps(signal)})
    detection, bundle = _detect(root)
    assert detection.verdict == "insufficient_data" and detection.series is None
    assert any("does not name a metric" in p for p in bundle.problems)


# --- severity ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "threshold", "median", "said"),
    [(0.4, 0.05, 0.01, "SLA/threshold breached"), (0.95, 0.9, 0.99, "threshold not breached"), (0.4, 0.05, None, "breached")],
)
def test_breach_direction_is_not_assumed_to_be_a_drop(value: float, threshold: float, median: float | None, said: str) -> None:
    signal = Signal("s", "metric", NOW, None, metric="m", value=value, threshold=threshold)
    baseline = None if median is None else {"median": median}
    run = SimpleNamespace(
        det=Detection("incident", "r", baseline=baseline),
        bundle=Bundle("b", signal=signal),
        blast_radius=lambda: {"count": 0, "components": [], "evidence_ids": []},
    )
    assert said in assess_severity(run)["reason"]  # type: ignore[arg-type]


# --- what the loader drops or normalises ---------------------------------------------------------------------


def test_skipped_rows_are_reported(tmp_path: Path) -> None:
    good = '{"ts": "2026-10-01T00:00:00Z", "level": "INFO", "message": "ok"}\n'
    csv = "ts,metric,value\n2026-10-01T00:00:00Z,m,1\nyesterday,m,2\n2026-10-01T02:00:00Z,m,n/a\n"
    bundle = _load(_write(tmp_path / "b", {"app_log.jsonl": good + "{cut off\n[1]\n", "metrics.csv": csv}))
    assert "app_log.jsonl: 2 rows unreadable, skipped" in bundle.problems
    assert "metrics.csv: 2 rows unreadable, skipped" in bundle.problems


def test_names_from_a_bundle_cannot_carry_line_breaks(tmp_path: Path) -> None:
    bad = "c1\n+++ b/evil\x00\u2028x"
    files = {
        "changes.json": json.dumps([{"id": bad, "component": bad, "summary": "s"}]),
        "events.json": json.dumps([{"id": bad, "service": bad, "component": bad}]),
        "runs.json": json.dumps([{"job": bad, "status": "failed"}]),
        "lineage.json": json.dumps({"edges": [{"from": bad, "to": "t"}]}),
    }
    bundle = _load(_write(tmp_path / "b", files))
    change, event = bundle.changes[0], bundle.events[0]
    names = [change.id, change.component, event.id, event.service, event.component, bundle.runs[0].job, bundle.lineage[0][0]]
    assert names == ["c1 +++ b/evil x"] * len(names)


@pytest.mark.parametrize(
    ("column", "said", "read"),
    [
        ("exec_phase", "FAILED", "failed"),
        ("phase", "SUCCEEDED", "succeeded"),
        ("run_state", "ERROR", "error"),
        ("result", "SUCCESS", "success"),
        ("mood", "FAILED", "unknown"),
    ],
)
def test_run_status_under_other_column_names(tmp_path: Path, column: str, said: str, read: str) -> None:
    rows = f"job,started_at,{column}\nload,2026-10-01T00:00:00Z,{said}\n"
    assert _load(_write(tmp_path / "b", {"runs.csv": rows})).runs[0].status == read
