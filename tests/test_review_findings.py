"""Faults that an outside review of the sandbox, the confidence rules and the approval gate found."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from alibi.config import load_config
from alibi.diagnose.citations import CheckedClaims, Claim
from alibi.diagnose.confidence import level_for
from alibi.investigate.suspects import Check, Suspect
from alibi.remediate import rehearse
from alibi.remediate.adapt import Adapter
from alibi.remediate.options import same_change
from alibi.remediate.rehearse import Rehearsal, Stage, adapter_file, with_adapter
from alibi.replay.runner import Artifact, ReplayResult, SuspectReplay
from alibi.replay.sandbox import ReplayState, SandboxError, Snapshot
from alibi.review import REVIEW_FILE, record, status


def _rehearse(monkeypatch: pytest.MonkeyPatch, runs: list[Snapshot], same_error: str | None = None) -> Rehearsal:
    kit = SimpleNamespace(
        artifacts=[None], artifacts_for=lambda sid: {0}, state=lambda use: None, metric_sql="", same_error=same_error
    )
    left = iter(runs)
    monkeypatch.setattr(rehearse, "run_snapshot", lambda *a: next(left))
    return Stage(kit, load_config(), 0.9, True).rehearse(["x"], [])  # type: ignore[arg-type]


ROWS = {"t": Counter({("a", 1): 2})}


def test_a_table_that_disappears_is_damage(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _rehearse(monkeypatch, [Snapshot(0.2, ROWS, []), Snapshot(1.0, ROWS, []), Snapshot(1.0, {}, [])])
    assert result.status == "side_effects" and result.rows_made_worse == 2


def test_a_table_too_large_to_compare_is_not_called_damage(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _rehearse(monkeypatch, [Snapshot(0.2, ROWS, []), Snapshot(1.0, ROWS, []), Snapshot(1.0, {}, ["t"])])
    assert result.status == "passed" and result.not_compared == ["t"]


def test_a_job_that_runs_again_but_spoils_rows_does_not_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    spoiled = Snapshot(1.0, {"t": Counter({("a", 9): 2})}, [])
    assert _rehearse(monkeypatch, [Snapshot(0, ROWS, []), Snapshot(1, ROWS, []), spoiled], "stop").status == "side_effects"
    assert (
        _rehearse(monkeypatch, [Snapshot(0, ROWS, []), Snapshot(1, ROWS, []), Snapshot(1, ROWS, [])], "stop").status == "passed"
    )


def test_an_adapter_never_takes_the_place_of_an_existing_step() -> None:
    adapter = Adapter.__new__(Adapter)
    object.__setattr__(adapter, "table", "orders")
    object.__setattr__(adapter, "sql", "select 1")
    state = ReplayState.__new__(ReplayState)
    object.__setattr__(state, "sql", {adapter_file(adapter): "select 2"})
    with pytest.raises(SandboxError, match="already has a step"):
        with_adapter(state, adapter)


@pytest.mark.parametrize(
    ("path", "removed", "same"),
    [
        ("sql/orders.sql", "limit 100", True),
        ("sql/orders.sql", "where active = true", False),  # another edit of the same file
        ("src/orders.py", "where active = true", True),  # another file, which the replay only imitates
    ],
)
def test_the_patch_and_the_rehearsal_are_the_same_edit(path: str, removed: str, same: bool) -> None:
    artifact = Artifact("revert_sql", "sql", "sql/orders.sql", "select *\nlimit 100", "select *\nlimit 10", "S1", "r")
    added = "limit 10" if removed.startswith("limit") else "where active = false"
    diff = f"--- a/{path}\n+++ b/{path}\n@@ -1,2 +1,2 @@\n select *\n-{removed}\n+{added}\n"
    assert same_change(diff, artifact) is same


def test_what_came_after_the_symptom_is_never_proven() -> None:
    replay = ReplayResult("complete", "", faithful=True)
    replay.per_suspect = [SuspectReplay("S1", "revert_sql", "t", 0, 0, 0.9, 0.9, True)]
    s = Suspect("S1", "commit", "change", "c", "c", None, None, "x", ["e#L1"])
    s.checks = {"timing": Check("against", "happened 40 min after the symptom began"), "lineage": Check("for", "x")}
    assert level_for(s, replay, 0.8).level == "UNKNOWN"
    s.checks["timing"] = Check("for", "x")
    assert level_for(s, replay, 0.8).level == "PROVEN"


def test_one_failing_claim_about_the_cause_is_enough() -> None:
    good, bad, side = Claim("root_cause", "a", ["e1"]), Claim("root_cause", "b", ["e9"]), Claim("chain", "c", ["e9"])
    assert not CheckedClaims([good], [(bad, "never retrieved")]).root_cause_ok
    assert CheckedClaims([good], [(side, "never retrieved")]).root_cause_ok


def test_an_approval_without_file_digests_does_not_count(run_once, tmp_path: Path) -> None:
    import shutil

    out = tmp_path / "out"
    shutil.copytree(run_once("running_example")[1], out)
    record(out, "approve", "A")
    assert status(out)[0] == "approve"
    review = json.loads((out / REVIEW_FILE).read_text())
    del review["files_sha256"]
    (out / REVIEW_FILE).write_text(json.dumps(review))
    assert status(out)[0] == "awaiting_review"
