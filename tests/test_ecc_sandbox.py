"""The replay time limit is hard, sandbox failures are explained, and large results stay out of the parent."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from alibi.config import AlibiConfig, ReplayConfig
from alibi.gateway import LocalDirAdapter, ReadOnlyGateway
from alibi.investigate.lineage import Lineage
from alibi.investigate.suspects import Suspect
from alibi.replay import sandbox
from alibi.replay.runner import run_replay
from alibi.replay.sandbox import OutOfTime, ReplayState, SandboxError, run_metric, run_snapshot

ROOT = Path(__file__).resolve().parents[1]
CSV = "id,v\n1,10\n2,20\n"
# DuckDB does not look for an interrupt while it is inside one of these
UNSTOPPABLE = [
    "SELECT list_reduce(range(60000000), (a, b) -> a + b)",
    "SELECT levenshtein(repeat('a', 60000), repeat('b', 60000))",
]
QUICK = ReplayConfig(statement_timeout_seconds=0.5, memory_limit="4GB")


def _state(sql: str = "SELECT 1", **kwargs) -> ReplayState:
    return ReplayState(**{"sql": {"p.sql": sql}, "config": {}, "tables": {"t": CSV}, "pipeline": ("p.sql",), **kwargs})


@pytest.mark.parametrize("query", UNSTOPPABLE)
def test_time_limit_stops_what_interrupt_cannot(query: str) -> None:
    run_metric(_state(), "SELECT 1", QUICK)  # whatever starts once has started
    began = time.monotonic()
    with pytest.raises(SandboxError, match="exceeded"):
        run_metric(_state(), query, QUICK)
    assert time.monotonic() - began < 4
    assert run_metric(_state(), "SELECT SUM(v) FROM t", QUICK) == 30.0


def test_deadline_stops_what_interrupt_cannot() -> None:
    run_metric(_state(), "SELECT 1", QUICK)
    began = time.monotonic()
    with pytest.raises(OutOfTime):
        run_metric(_state(), UNSTOPPABLE[0], ReplayConfig(memory_limit="4GB"), deadline=began + 1)
    assert time.monotonic() - began < 4


def test_a_killed_run_leaves_no_copy_of_the_data(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    with pytest.raises(SandboxError):
        run_metric(_state(), UNSTOPPABLE[0], QUICK)
    assert not list(tmp_path.glob("alibi-replay-*"))


def test_a_timeout_never_counts_as_production_error() -> None:
    state = _state(UNSTOPPABLE[0], same_error="statement exceeded 0.5s")
    with pytest.raises(SandboxError):
        run_snapshot(state, "SELECT 1", QUICK)


@pytest.mark.parametrize(
    "kwargs",
    [{"config_table": "t"}, {"config_table": "T"}, {"tables": {"a": CSV, "A": CSV}}],
)
def test_clashing_table_names_are_refused(kwargs: dict) -> None:
    with pytest.raises(SandboxError, match="used twice"):
        run_metric(_state(**kwargs), "SELECT 1", ReplayConfig())


def test_a_large_select_in_a_pipeline_step_stays_out_of_the_parent() -> None:
    pytest.importorskip("resource")
    script = """
import resource, sys
from alibi.config import AlibiConfig, ReplayConfig
from alibi.gateway import LocalDirAdapter, ReadOnlyGateway
from alibi.investigate.lineage import Lineage
from alibi.investigate.suspects import Suspect
from alibi.replay import sandbox
from alibi.replay.sandbox import ReplayState, run_metric
from alibi.replay.runner import run_replay

state = ReplayState(sql={"p.sql": "SELECT * FROM range(5000000)"}, config={}, tables={}, pipeline=("p.sql",))
assert run_metric(state, "SELECT 1", ReplayConfig()) == 1.0
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print(peak if sys.platform == "darwin" else peak * 1024)
"""
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    done = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, check=True, timeout=60)
    assert int(done.stdout) < 300 * 1024 * 1024  # five million Python rows would take far more


@pytest.mark.parametrize("manifest", ["- a\n- b\n", "just text\n"])
def test_a_manifest_that_is_not_a_mapping_is_refused(tmp_path: Path, manifest: str) -> None:
    (tmp_path / "replay").mkdir()
    (tmp_path / "replay" / "manifest.yaml").write_text(manifest)
    res = run_replay(ReadOnlyGateway(LocalDirAdapter(tmp_path)), ["replay/manifest.yaml"], [], Lineage(), None, AlibiConfig())
    assert res.status == "failed" and "mapping" in res.detail


def test_a_timed_out_replay_names_what_could_not_be_replayed(tmp_path: Path) -> None:
    replay = tmp_path / "replay"
    replay.mkdir()
    (replay / "p.sql").write_text("CREATE TABLE s AS SELECT list_reduce(range(60000000), (a, b) -> a + b) AS x")
    (replay / "manifest.yaml").write_text(
        "pipeline: [p.sql]\nmetric_query: SELECT x FROM s\n"
        "changes:\n  - {action: revert_config, target: k, before: '1', after: '2', change_id: c1}\n"
    )
    suspect = Suspect("c1", "config", "change", "job", None, None, None, "", [])
    cfg = AlibiConfig(replay=QUICK)
    res = run_replay(ReadOnlyGateway(LocalDirAdapter(tmp_path)), ["replay/manifest.yaml"], [suspect], Lineage(), None, cfg)
    assert res.status == "failed" and "exceeded" in res.detail
    assert res.not_replayable == ["c1"] and not res.per_suspect


def test_a_worker_that_dies_is_reported_and_replaced(monkeypatch) -> None:
    run_metric(_state(), "SELECT 1", ReplayConfig())
    real = sandbox._take_worker

    def dead() -> object:
        worker = real()
        worker.process.kill()
        worker.process.join()
        return worker

    monkeypatch.setattr(sandbox, "_take_worker", dead)
    with pytest.raises(SandboxError, match="stopped before finishing"):
        run_metric(_state(), "SELECT 1", ReplayConfig())
    monkeypatch.setattr(sandbox, "_take_worker", real)
    assert run_metric(_state(), "SELECT 2", ReplayConfig()) == 2.0
