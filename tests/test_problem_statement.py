"""Requirements from the problem statement that both levels share: alert grouping, severity with business impact, first affected
component, recorded loop-backs, summary-first report, and a human gate the agent cannot pass."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config
from alibi.report.package import HumanGate, Package, ProposedAction, Recommendation


def test_every_package_stops_at_the_human_gate(run_once) -> None:
    for name in ("running_example", "t_missing", "t_seasonal"):
        pkg, out = run_once(name)
        gate = json.loads((out / "package.json").read_text())["human_gate"]
        assert gate["state"] == "awaiting_review" and gate["decision"] is None and gate["applied"] is False
        assert set(gate["options"]) == {"approve", "reject", "request_more_investigation"}
        assert pkg.changes_applied is False and pkg.recommendation.status == "proposed_not_applied"
        assert not (out / "review.json").exists(), "only a person's decision creates review.json"


def test_agent_cannot_pass_the_gate_or_mark_anything_applied() -> None:
    for bad in ({"decision": "approve"}, {"state": "approved"}, {"applied": True}, {"decided_by": "alibi"}):
        with pytest.raises(ValidationError):
            HumanGate(**bad)
    schema = Package.model_json_schema()
    for model in (ProposedAction, Recommendation):
        assert model.model_json_schema()["properties"]["status"]["const"] == "proposed_not_applied"
    assert schema["properties"]["changes_applied"]["const"] is False
    assert schema["$defs"]["HumanGate"]["properties"]["decision"]["type"] == "null"


def test_severity_names_business_impact_sla_and_spread(run_once) -> None:
    pkg, _ = run_once("running_example")
    sev = pkg.severity
    assert sev["level"] in ("SEV1", "SEV2", "SEV3")
    assert "breached" in sev["reason"] and "downstream" in sev["reason"] and "business impact" in sev["reason"]
    assert sev["business_impact"] and all(b["evidence_id"] for b in sev["business_impact"])
    known = {e.id for e in pkg.evidence}
    assert all(e in known for e in sev["evidence_ids"])
    assert pkg.first_affected_component["name"]
    assert pkg.alerts["grouped"]


def test_without_catalog_business_impact_is_listed_as_missing(bundles: Path, tmp_path: Path) -> None:
    b = tmp_path / "b"
    shutil.copytree(bundles / "running_example", b)
    shutil.rmtree(b / "catalog")
    pkg = investigate(b, tmp_path / "o", Options(config=load_config()))
    assert "business impact unknown" in pkg.severity["reason"]
    assert any(m["item"] == "service catalog" for m in pkg.missing_evidence)


def test_report_opens_with_summary_then_collapsible_detail(run_once) -> None:
    _, out = run_once("running_example")
    html = (out / "report.html").read_text()
    summary, gate, first_detail = html.index('class="summary"'), html.index('class="gate"'), html.index('class="section"')
    assert summary < gate < first_detail
    assert html.count('<details class="section"') >= 5
    assert 'href="#ev-' in html[:first_detail]  # evidence links already in the summary


# Recorded loop-backs are tested in tests/test_investigate.py::test_thin_evidence_loops_back_and_widens_window.


def test_repeat_notifications_are_marked_duplicate(bundles: Path, tmp_path: Path) -> None:
    """FAQ Q24/Q30: a repeat of an alert already counted is a duplicate, not a new symptom; the verdict is unchanged."""
    src = tmp_path / "dup"
    shutil.copytree(bundles / "running_example", src)
    alerts = json.loads((src / "alerts.json").read_text())
    repeat = dict(alerts[-1])
    repeat["fired_at"] = repeat["fired_at"].replace(":36:", ":41:")
    (src / "alerts.json").write_text(json.dumps([*alerts, repeat]))
    base = investigate(bundles / "running_example", tmp_path / "a", Options(config=load_config()))
    pkg = investigate(src, tmp_path / "b", Options(config=load_config()))
    assert len(pkg.alerts["duplicates"]) == 1
    assert pkg.alerts["grouped"] == base.alerts["grouped"] and pkg.alerts["unrelated"] == base.alerts["unrelated"]
    assert (pkg.verdict, pkg.confidence["level"]) == (base.verdict, base.confidence["level"])


def test_dependencies_duration_assumptions_and_compute_are_reported(run_once) -> None:
    """FAQ Q46 (duration, freshness), Q48 (assumptions apart), Q59 #9 (upstream and downstream), Q78 (compute)."""
    pkg, _ = run_once("running_example")
    assert pkg.dependencies["upstream"] and pkg.dependencies["downstream"]
    assert all(d["hops"] >= 1 for d in pkg.dependencies["upstream"])
    assert pkg.severity["duration_hours"] is not None and "disrupted for" in pkg.severity["reason"]
    assert any("reduced mode" in a["basis"] for a in pkg.assumptions)
    assert pkg.usage["cpu_seconds"] >= 0 and "peak_memory_mb" in pkg.usage


def test_assumptions_are_listed_when_evidence_is_missing(run_once) -> None:
    pkg, _ = run_once("t_missing")
    assert pkg.assumptions, "a bundle with missing evidence must say what was assumed"
