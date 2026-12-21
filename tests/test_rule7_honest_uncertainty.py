"""Rule 7: weak evidence gives an honest UNKNOWN that names what is missing, never a confident guess."""

from __future__ import annotations

import json
from pathlib import Path

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config


def test_missing_evidence_gives_unknown_and_lists_gaps(run_once) -> None:
    pkg, _ = run_once("t_missing")
    assert pkg.verdict == "incident"
    assert pkg.confidence["level"] == "UNKNOWN"
    assert pkg.root_cause is None
    missing = {m["item"] for m in pkg.missing_evidence}
    assert {"changes", "lineage", "logs"} <= missing


def test_signal_only_bundle(tmp_path: Path) -> None:
    b = tmp_path / "b"
    b.mkdir()
    (b / "signal.json").write_text(json.dumps({"metric": "orders_per_min", "value": 3, "observed_at": "2026-12-01T10:00:00Z"}))
    pkg = investigate(b, tmp_path / "out", Options(config=load_config()))
    assert pkg.verdict == "insufficient_data"
    assert pkg.root_cause is None and pkg.confidence["level"] == "UNKNOWN"
    assert len(pkg.missing_evidence) >= 5


def test_no_replay_never_claims_proven(run_once) -> None:
    pkg, _ = run_once("t_no_replay")
    assert pkg.confidence["level"] in ("SUPPORTED", "SUSPECTED", "UNKNOWN")
    assert any(m["item"] == "replay material" for m in pkg.missing_evidence)
