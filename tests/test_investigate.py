"""Stage 2: LLM hypotheses and tool use under code control; loops; lineage and control evidence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config
from alibi.llm.fake import FakeProvider


def _trace(out: Path) -> list[dict]:
    return [json.loads(x) for x in (out / "trace.jsonl").read_text().splitlines()]


def test_llm_hypotheses_and_tools_run_under_code_control(bundles: Path, tmp_path: Path) -> None:
    hyps = {
        "hypotheses": [
            {"suspect_id": "not-a-suspect", "statement": "made up", "confirm_if": "x", "rule_out_if": "y"},
            {"suspect_id": "PLACEHOLDER", "statement": "s", "confirm_if": "c", "rule_out_if": "r"},
        ],
        "tool_calls": [
            {"tool": "search", "args": {"pattern": "429"}, "reason": "check throttling"},
            {"tool": "delete_everything", "args": {}, "reason": "should be refused"},
            {"tool": "read_file", "args": {"path": "../../etc/passwd"}, "reason": "should be refused"},
        ],
    }
    plain = investigate(bundles / "running_example", tmp_path / "p", Options(config=load_config()))
    hyps["hypotheses"][1]["suspect_id"] = plain.suspects[0].id

    fake = FakeProvider(
        scripts={
            "hypotheses.v1": [json.dumps(hyps)],
            "tool_plan.v1": [json.dumps({"tool_calls": [], "done": True, "reason": "enough"})],
        }
    )
    out = tmp_path / "o"
    pkg = investigate(bundles / "running_example", out, Options(config=load_config(), provider=fake))
    assert [h["suspect_id"] for h in pkg.hypotheses] == [plain.suspects[0].id]
    steps = _trace(out)
    assert any(s["action"] == "tool_rejected" and s["tool"] == "delete_everything" for s in steps)
    refused = [s for s in steps if s["action"] == "tool_call" and s.get("tool") == "read_file"]
    assert refused and "refused" in refused[0]["error"]
    assert pkg.confidence["level"] == "PROVEN"
    assert pkg.mode == "full"


def test_invalid_llm_replies_retry_then_degrade(bundles: Path, tmp_path: Path) -> None:
    fake = FakeProvider(scripts={"hypotheses.v1": ["not json at all"], "diagnosis.v1": ['{"what": 1}']})
    out = tmp_path / "o"
    pkg = investigate(bundles / "running_example", out, Options(config=load_config(), provider=fake))
    steps = _trace(out)
    assert sum(1 for s in steps if s["action"] == "llm_invalid" and s["prompt"] == "hypotheses.v1") == 3
    assert any(s["action"] == "llm_gave_up" for s in steps)
    assert pkg.hypotheses, "fell back to code-ranked hypotheses"
    assert pkg.root_cause is not None and pkg.confidence["level"] == "PROVEN"


def test_llm_cannot_pick_a_different_root_cause_than_the_evidence(bundles: Path, tmp_path: Path) -> None:
    plain = investigate(bundles / "running_example", tmp_path / "p", Options(config=load_config()))
    other = next(s.id for s in plain.suspects if s.id != plain.root_cause.suspect_id)
    diag = {"root_cause_suspect_id": other, "what": "w", "where": "x", "why": "y", "root_cause_evidence_ids": ["signal.json#r0"]}
    fake = FakeProvider(scripts={"diagnosis.v1": [json.dumps(diag)]})
    out = tmp_path / "o"
    pkg = investigate(bundles / "running_example", out, Options(config=load_config(), provider=fake))
    assert pkg.root_cause.suspect_id == plain.root_cause.suspect_id
    assert any(s["action"] == "writer_disagreed" for s in _trace(out))


def test_confidence_field_from_llm_is_ignored(bundles: Path, tmp_path: Path) -> None:
    plain = investigate(bundles / "t_no_replay", tmp_path / "p", Options(config=load_config()))
    diag = {
        "root_cause_suspect_id": plain.root_cause.suspect_id if plain.root_cause else None,
        "what": "w",
        "where": "x",
        "why": "y",
        "confidence": "PROVEN",
        "level": "PROVEN",
        "root_cause_evidence_ids": ["signal.json#r0"],
    }
    fake = FakeProvider(scripts={"diagnosis.v1": [json.dumps(diag)]})
    pkg = investigate(bundles / "t_no_replay", tmp_path / "o", Options(config=load_config(), provider=fake))
    assert pkg.confidence["level"] == plain.confidence["level"] != "PROVEN"


def _mini_bundle(d: Path, change_hours_before: int) -> None:
    d.mkdir()
    rows = ["ts,metric,component,segment,value"]
    from datetime import UTC, datetime, timedelta

    t0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
    for h in range(24 * 20):
        ts = t0 - timedelta(hours=24 * 20 - h)
        for seg in ("A", "B"):
            bad = seg == "A" and ts >= t0 - timedelta(hours=2)
            rows.append(f"{ts.isoformat()},success_rate,report_job,{seg},{0.5 if bad else 0.99 + (h % 3) * 0.001}")
    (d / "metrics.csv").write_text("\n".join(rows) + "\n")
    (d / "signal.json").write_text(
        json.dumps(
            {
                "metric": "success_rate",
                "component": "report_job",
                "segment": "A",
                "value": 0.5,
                "observed_at": t0.isoformat(),
                "condition": "below",
            }
        )
    )
    (d / "lineage.json").write_text(
        json.dumps({"edges": [{"from": "source_db", "to": "etl"}, {"from": "etl", "to": "report_job"}]})
    )
    (d / "changes.json").write_text(
        json.dumps(
            [
                {
                    "id": "C-1",
                    "ts": (t0 - timedelta(hours=change_hours_before)).isoformat(),
                    "kind": "config",
                    "component": "etl",
                    "summary": "etl filter changed",
                    "author": "x",
                    "scope": ["A"],
                },
            ]
        )
    )


def test_control_comparison_supports_scoped_change(tmp_path: Path) -> None:
    _mini_bundle(tmp_path / "b", 3)
    pkg = investigate(tmp_path / "b", tmp_path / "o", Options(config=load_config()))
    assert pkg.root_cause.suspect_id == "C-1"
    assert pkg.confidence["level"] == "SUPPORTED"


@pytest.mark.parametrize(("peer", "level"), [(0.96, "SUPPORTED"), (0.6, "UNKNOWN")])
def test_a_peer_that_only_wobbles_is_still_a_healthy_control(tmp_path: Path, peer: float, level: str) -> None:
    _mini_bundle(tmp_path / "b", 3)
    path = tmp_path / "b" / "metrics.csv"
    rows = path.read_text().splitlines()
    last = max(i for i, row in enumerate(rows) if ",B," in row)
    rows[last] = f"{rows[last].rsplit(',', 1)[0]},{peer}"
    path.write_text("\n".join(rows) + "\n")
    pkg = investigate(tmp_path / "b", tmp_path / "o", Options(config=load_config()))
    assert pkg.confidence["level"] == level


def test_thin_evidence_loops_back_and_widens_window(tmp_path: Path) -> None:
    _mini_bundle(tmp_path / "b", 100)
    out = tmp_path / "o"
    pkg = investigate(tmp_path / "b", out, Options(config=load_config()))
    assert pkg.loops and "widening lookback" in pkg.loops[0]["reason"]
    assert any(s["action"] == "loop_back" for s in _trace(out))
    assert pkg.root_cause is not None and pkg.root_cause.suspect_id == "C-1"
