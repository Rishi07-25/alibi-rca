"""Definition of done: the running example names the quiet commit PROVEN and the loud API errors as minor."""

from __future__ import annotations

import json
from pathlib import Path


def test_running_example(run_once, truth_dir: Path) -> None:
    pkg, _ = run_once("running_example")
    truth = json.loads((truth_dir / "running_example.json").read_text())
    assert pkg.verdict == "incident"
    assert pkg.root_cause is not None and pkg.root_cause.suspect_id in truth["root_cause_ids"]
    assert pkg.confidence["level"] == "PROVEN"
    loud = [s for s in pkg.suspects if s.loudness > 50]
    assert loud, "the API errors are a suspect"
    assert all(s.status == "contributor" and "minor" in s.reason for s in loud)
    assert all(s.loudness == 0 for s in pkg.suspects if s.id == pkg.root_cause.suspect_id)
    assert any(s.status == "rejected" and "alibi" in s.reason for s in pkg.suspects)
