"""Rule 10: outputs say what was and was not done; the report is built from the published schema."""

from __future__ import annotations

import json
from pathlib import Path

from alibi.report.html import render_html
from alibi.report.package import Package, package_json_schema

ROOT = Path(__file__).resolve().parents[1]


def test_published_schema_matches_model() -> None:
    published = json.loads((ROOT / "schemas" / "package.schema.json").read_text())
    assert published == package_json_schema(), "run `python -m alibi.report.schema` to republish"


def test_package_validates_and_reduced_mode_is_labelled(run_once) -> None:
    pkg, out = run_once("running_example")
    data = json.loads((out / "package.json").read_text())
    Package.model_validate(data)
    assert data["mode"] == "reduced_no_llm"
    assert "REDUCED MODE" in data["mode_note"]
    assert "REDUCED MODE" in (out / "report.html").read_text()
    assert data["recommendation"]["status"] == "proposed_not_applied" and data["changes_applied"] is False
    assert data["review_state"] == "awaiting_human_review"
    assert data["usage"]["provider"] == "none" and data["usage"]["tokens_in"] == 0


def test_report_is_generated_only_from_package(run_once) -> None:
    _, out = run_once("running_example")
    data = json.loads((out / "package.json").read_text())
    assert render_html(data) == (out / "report.html").read_text()


def test_report_escapes_bundle_text(run_once) -> None:
    pkg, out = run_once("running_example")
    data = json.loads((out / "package.json").read_text())
    data["root_cause"]["what"] = "<script>alert(1)</script><img src=x onerror=alert(2)>"
    html = render_html(data)
    assert "<script>alert(1)" not in html and "<img src=x" not in html
    assert "&lt;script&gt;" in html


def test_report_is_self_contained(run_once) -> None:
    _, out = run_once("running_example")
    html = (out / "report.html").read_text()
    assert "<script" not in html and "<link" not in html
    assert 'src="http' not in html and "url(http" not in html


def test_trace_records_every_stage(run_once) -> None:
    _, out = run_once("running_example")
    steps = [json.loads(line) for line in (out / "trace.jsonl").read_text().splitlines()]
    stages = {s["stage"] for s in steps}
    assert {"load", "detect", "investigate", "replay", "diagnose", "recommend", "report"} <= stages
    assert any(s["action"] == "tool_call" and "evidence_ids" in s for s in steps)
    assert any(s["action"] == "suspect_opened" for s in steps)
