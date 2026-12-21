"""The loader is tolerant: unknown and malformed files are noted, never fatal; formats are recognised by content."""

from __future__ import annotations

import json
from pathlib import Path

from alibi.agent import Options
from alibi.api import investigate
from alibi.bundle.loader import load_bundle
from alibi.config import load_config
from alibi.gateway import LocalDirAdapter, ReadOnlyGateway


def _load(d: Path):
    return load_bundle(ReadOnlyGateway(LocalDirAdapter(d)), d.name)


def test_formats_recognised_by_content_not_name(tmp_path: Path) -> None:
    d = tmp_path / "b"
    d.mkdir()
    (d / "a.json").write_text(json.dumps({"metric": "lag", "value": 9, "observed_at": "2026-01-02T03:00:00Z"}))
    (d / "x1.txt").write_text("2026-01-02T02:00:00Z ERROR [loader] boom\n2026-01-02T02:01:00Z INFO [loader] ok\n")
    (d / "x2.dat").write_text("ts,metric,value,component\n2026-01-01T00:00:00Z,lag,1,loader\n2026-01-01T01:00:00Z,lag,2,loader\n")
    (d / "x3.yml").write_text("edges:\n  - {from: source, to: loader}\n")
    (d / "x4").write_text(
        "commit 0123456789abcdef\nAuthor: a <a@b.example>\nDate:   Fri Jan 2 01:00:00 2026 +0000\n\n    change loader\n"
    )
    (d / "x5.patch").write_text("diff --git a/l.py b/l.py\n--- a/l.py\n+++ b/l.py\n@@ -1 +1 @@\n-a\n+b\n")
    b = _load(d)
    assert b.signal is not None and b.signal.metric == "lag"
    assert len(b.logs) == 2 and b.logs[0].component == "loader"
    assert len(b.metrics) == 2
    assert b.lineage and b.lineage[0][:2] == ("source", "loader")
    assert any(c.id == "0123456789abcdef" for c in b.changes)
    assert any(c.diff for c in b.changes)


def test_malformed_and_binary_files_do_not_crash(tmp_path: Path) -> None:
    d = tmp_path / "b"
    d.mkdir()
    (d / "signal.json").write_text(json.dumps({"metric": "m", "value": 1, "observed_at": "2026-01-02T03:00:00Z"}))
    (d / "broken.json").write_text("{ not json ")
    (d / "bad.yaml").write_text("a: [unclosed\n")
    (d / "blob.bin").write_bytes(bytes(range(256)) * 10)
    (d / "empty.log").write_text("")
    (d / "weird.csv").write_text('a,b\n"unterminated,1\n')
    (d / "changes.json").write_text(json.dumps([{"id": 1, "ts": "not a time", "kind": None}]))
    b = _load(d)
    assert b.signal is not None
    assert any("broken.json" in p for p in b.problems)
    pkg = investigate(d, tmp_path / "out", Options(config=load_config()))
    assert pkg.verdict in ("incident", "false_alarm", "insufficient_data")


def test_signal_variants(tmp_path: Path) -> None:
    for i, sig in enumerate(
        [
            {"type": "job_failure", "job": "nightly_load", "status": "failed", "fired_at": 1767225600},
            {"alertname": "HighErrors", "service": "api", "startsAt": "2026-01-01T00:00:00Z"},
            "ALERT 2026-01-01 00:00:00 checkout latency high",
        ]
    ):
        d = tmp_path / f"b{i}"
        d.mkdir()
        (d / ("signal.txt" if isinstance(sig, str) else "signal.json")).write_text(
            sig if isinstance(sig, str) else json.dumps(sig)
        )
        pkg = investigate(d, tmp_path / f"o{i}", Options(config=load_config()))
        assert pkg.incident["signal"]["observed_at_utc"] is not None


def test_missing_signal_uses_alert_or_reports(tmp_path: Path) -> None:
    d = tmp_path / "b"
    d.mkdir()
    (d / "notes.txt").write_text("nothing useful here")
    pkg = investigate(d, tmp_path / "o", Options(config=load_config()))
    assert pkg.verdict == "insufficient_data"
    assert any(m["item"] == "signal" for m in pkg.missing_evidence)


def test_timezones_normalised_and_originals_kept(run_once) -> None:
    pkg, _ = run_once("running_example")
    assert all(t.ts_utc.endswith("Z") for t in pkg.timeline)
    assert any(t.ts_original and "+05:30" in t.ts_original for t in pkg.timeline) or pkg.incident["signal"][
        "observed_at_original"
    ].endswith("+05:30")
