"""Alibi must not sound more certain than its evidence: unmeasured, unread or skipped things are said to be so."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb
import pytest
import yaml

from alibi.agent import Options, Run
from alibi.bundle.records import Bundle, Change, LogLine, MetricPoint, RunRecord, Signal
from alibi.config import load_config
from alibi.detect.detector import Detection
from alibi.detect.stats import MetricIndex, SeriesKey
from alibi.gateway import LocalDirAdapter, ReadOnlyGateway
from alibi.gateway import adapter as adapter_module
from alibi.investigate import suspects as checks
from alibi.investigate.lineage import Lineage
from alibi.investigate.suspects import Suspect
from alibi.replay import runner

NOW = datetime(2030, 5, 20, 12, tzinfo=UTC)
CHANGED = NOW - timedelta(hours=3)


def _suspect(sid: str = "S1", component: str = "loader", **kw) -> Suspect:
    node = kw.pop("node", None)
    return Suspect(sid, "config", "change", component, node, CHANGED, None, "changed factor", ["e#L1"], **kw)


# --- 1. a replay entry is credited to the right component ------------------------------------------------


def test_match_without_lineage_compares_component_names() -> None:
    suspects = [_suspect("A", "billing"), _suspect("B", "Warehouse")]
    by_id = {s.id: s for s in suspects}
    entry = {"match": {"kind": "config", "component": "warehouse"}}
    assert runner._match(entry, by_id, suspects, Lineage()) == "B"
    assert runner._match({"match": {"component": "shipping"}}, by_id, suspects, Lineage()) is None


def test_match_never_matches_an_empty_component() -> None:
    suspects = [_suspect("A", ""), _suspect("B", None)]
    by_id = {s.id: s for s in suspects}
    for match in ({"kind": "config"}, {"component": ""}, {"component": "??"}):
        assert runner._match({"match": match}, by_id, suspects, Lineage()) is None


# --- replay material used below --------------------------------------------------------------------------

MANIFEST = {
    "changes": [{"action": "revert_config", "target": "factor", "before": 1, "after": 0, "change_id": "S1"}],
    "pipeline": ["p.sql"],
    "tables": {"inp": "inp.csv"},
    "config": {"factor": 1},
    "metric_query": "SELECT v FROM outp",
}
PIPELINE = "CREATE TABLE outp AS SELECT SUM(x) * (SELECT CAST(value AS DOUBLE) FROM alibi_config) AS v FROM inp;"


def _material(root: Path, manifest: object = MANIFEST, csv: str = "x\n1\n2\n") -> tuple[ReadOnlyGateway, list[str]]:
    d = root / "replay"
    d.mkdir(parents=True)
    (d / "manifest.yaml").write_text(manifest if isinstance(manifest, str) else yaml.safe_dump(manifest))
    (d / "p.sql").write_text(PIPELINE)
    (d / "inp.csv").write_text(csv)
    gw = ReadOnlyGateway(LocalDirAdapter(root))
    return gw, gw.list_files()


def _replay(gw: ReadOnlyGateway, files: list[str], observed: float | None = 0.0, **kw) -> runner.ReplayResult:
    return runner.run_replay(gw, files, [_suspect()], Lineage(), observed, load_config(), **kw)


# --- 2. no measured value means fidelity was not checked -------------------------------------------------


def test_replay_without_a_measured_value_is_not_faithful(tmp_path: Path) -> None:
    gw, files = _material(tmp_path)
    res = _replay(gw, files, observed=None)
    assert res.status == "unfaithful" and not res.faithful
    assert "fidelity was not checked" in res.detail
    assert not res.per_suspect


def test_agent_compares_with_the_measured_value_when_the_signal_has_none(tmp_path: Path) -> None:
    run = Run(tmp_path / "b", Options(config=load_config()))
    run.gw, files = _material(tmp_path / "b")
    run.bundle = Bundle("b", replay_files=files)
    run.bundle.signal = Signal("sig#L1", "metric", NOW, None, metric="m")
    run.index = MetricIndex([MetricPoint("m#L1", NOW, "m", 0.0)], run.opts.config.detect)
    run.det = Detection("incident", "r", series=SeriesKey("m", None, None))
    run.suspects = [_suspect()]
    run._replay()
    assert run.replay.observed_value == 0.0 and run.replay.faithful


# --- 3. no data is not healthy ---------------------------------------------------------------------------


def _hourly(segment: str, days: int, latest: float, component: str = "loader") -> list[MetricPoint]:
    """``days`` days of normal history at the hours around the alert, then today's value."""
    out = []
    for hours_back in range(4):
        ts = NOW - timedelta(hours=hours_back)
        out.append(MetricPoint(f"{segment}-0-{hours_back}", ts, "m", latest, component, segment))
        for d in range(1, days + 1):
            out.append(MetricPoint(f"{segment}-{d}-{hours_back}", ts - timedelta(days=d), "m", 100.0, component, segment))
    return out


def _index(points: list[MetricPoint]) -> MetricIndex:
    return MetricIndex(points, load_config().detect)


def test_a_peer_without_a_baseline_is_not_a_healthy_control() -> None:
    index = _index(_hourly("north", 14, 10.0) + _hourly("south", 0, 100.0))
    det = Detection("incident", "r", series=SeriesKey("m", "loader", "north"))
    got = checks._control(_suspect(scope=["north"]), Bundle("b"), det, index, NOW)
    assert got.result == "unknown" and "south" in got.detail


def test_a_peer_without_a_baseline_is_left_out_of_the_healthy_list() -> None:
    index = _index(_hourly("north", 14, 10.0) + _hourly("south", 14, 100.0) + _hourly("east", 0, 100.0))
    det = Detection("incident", "r", series=SeriesKey("m", "loader", "north"))
    got = checks._control(_suspect(scope=["north"]), Bundle("b"), det, index, NOW)
    assert got.result == "for"
    assert "south stayed healthy" in got.detail and "no data for east" in got.detail


def test_output_without_a_baseline_is_not_normal() -> None:
    index = _index(_hourly("north", 0, 100.0))
    graph = Lineage.build([("loader", "report", "l#L1")])
    got = checks._output(_suspect(node="loader"), Detection("incident", "r"), graph, index, NOW)
    assert got.result == "unknown"


def test_an_unmeasured_metric_does_not_clear_an_earlier_change(tmp_path: Path) -> None:
    run = Run(tmp_path, Options(config=load_config()))
    run.index = _index(_hourly("north", 0, 100.0))
    run.det = Detection("incident", "r", series=SeriesKey("m", "loader", "north"))
    earlier, later = _suspect("A"), _suspect("B")
    earlier.ts, later.ts = NOW - timedelta(hours=3), NOW
    assert not run._outlived(earlier, later)


# --- 4. a run that is still going, or whose end was not read, is neither a success nor a failure ----------


def _run(job: str, hours: float, status: str, segment: str | None = None, error: str = "") -> RunRecord:
    ts = NOW - timedelta(hours=hours)
    return RunRecord(f"r#{job}{hours}{segment}", job, ts, ts, status, error, segment=segment)


@pytest.mark.parametrize("status", ["unknown", "running", "in_progress", "queued"])
def test_unsettled_controls_are_not_successes(status: str) -> None:
    bundle = Bundle("b", runs=[_run("a", 2, "failed", "north"), _run("a", 1, status, "south")])
    got = checks._control_runs(_suspect(), bundle, {"north"}, NOW)
    assert got.result == "unknown" and "1 run" in got.detail


def test_unsettled_runs_are_left_out_of_failure_rates() -> None:
    runs = [_run("a", 2, "failed", "north"), _run("a", 1.5, "running", "north"), _run("a", 1, "success", "south")]
    got = checks._control_runs(_suspect(), Bundle("b", runs=runs), {"north"}, NOW)
    assert got.result == "for" and "failed 100% of runs" in got.detail and "left out" in got.detail


@pytest.mark.parametrize(("earlier", "later"), [("running", None), ("success", "unknown")])
def test_unsettled_runs_do_not_make_a_before_and_after_comparison(earlier: str, later: str | None) -> None:
    runs = [_run("loader", 5, earlier), _run("loader", 2, "failed")]
    runs += [_run("loader", 1, later)] if later else []
    change = Change("c#L1", "S1", CHANGED, None, "config", "loader", "changed retry_window")
    line = LogLine("l#L1", NOW - timedelta(hours=2), None, "ERROR", "loader", "bad value for retry_window")
    bundle = Bundle("b", changes=[change], logs=[line], runs=runs)
    s = _suspect()
    s.summary = change.summary
    got = checks._wording(s, bundle, Detection("incident", "r"), Lineage(), NOW)
    assert got.result == "for" and not got.decisive


# --- 5. unreadable replay material stops the replay, not the investigation -------------------------------

BOMB = 'a: &a ["x","x","x","x","x","x","x","x","x"]\nb: &b [*a,*a,*a,*a,*a,*a,*a,*a,*a]\n'
BOMB += "changes: []\npipeline: [p.sql]\nmetric_query: SELECT 1\nconfig: {k: *b}\n"


@pytest.mark.parametrize(
    "manifest",
    [
        [1, 2],
        MANIFEST | {"changes": ["x"]},
        MANIFEST | {"changes": {"a": 1}},
        MANIFEST | {"tables": ["a"]},
        MANIFEST | {"pipeline": "p.sql"},
        MANIFEST | {"config": {"k": ["nested"]}},
        MANIFEST | {"changes": [MANIFEST["changes"][0] | {"after": {"n": 1}}]},
        BOMB,
    ],
)
def test_misshapen_manifest_is_reported_not_raised(tmp_path: Path, manifest: object) -> None:
    res = _replay(*_material(tmp_path, manifest))
    assert res.status == "failed" and "replay material unreadable" in res.detail


def test_a_table_that_cannot_be_loaded_is_reported_not_raised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args, **kwargs):
        raise duckdb.InvalidInputException("cannot load table")

    monkeypatch.setattr(runner, "run_metric", broken)
    res = _replay(*_material(tmp_path))
    assert res.status == "failed" and "cannot load table" in res.detail


def test_cut_off_replay_material_is_not_replayed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(adapter_module, "MAX_FILE_BYTES", 400)
    res = _replay(*_material(tmp_path, csv="x\n" + "1\n" * 500))
    assert res.status == "failed" and "cut off" in res.detail


# --- 6. what was skipped is in the report ----------------------------------------------------------------


def test_a_suspect_whose_replay_raised_is_listed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = runner.run_metric

    def flaky(state, *args, **kwargs):
        if flaky.calls >= 2:
            raise runner.SandboxError("boom")
        flaky.calls += 1
        return real(state, *args, **kwargs)

    flaky.calls = 0
    monkeypatch.setattr(runner, "run_metric", flaky)
    res = _replay(*_material(tmp_path))
    assert res.status == "partial" and res.not_replayable == ["S1"]


def test_missing_lists_everything_that_was_skipped(tmp_path: Path) -> None:
    run = Run(tmp_path, Options(config=load_config()))
    run.gw = ReadOnlyGateway(LocalDirAdapter(tmp_path))
    run.gw.truncated.append("logs/big.log")
    run.bundle = Bundle("b", problems=["x.json: malformed, skipped"], runs=[_run("a", 1, "running")])
    run.det = Detection("incident", "r", notes=["missing: error logs for the alerting component"])
    run.replay = runner.ReplayResult("partial", "S1: replay failed (boom). ", pairs=[{"suspects": ["A", "B"], "error": "boom"}])
    found = {m["item"]: m["impact"] for m in run.missing()}
    assert "x.json: malformed, skipped" in found["unread input"]
    assert "logs/big.log" in found["rest of a truncated file"]
    assert "replay failed" in found["complete replay"]
    assert "boom" in found["replay of A + B"]
    assert "error logs for the alerting component" in found
    assert "1 of 1" in found["outcome of unfinished runs"]
