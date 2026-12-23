"""The local dashboard runs the real agent, keeps bundles untouched and answers only to its own page."""

from __future__ import annotations

import hashlib
import http.client
import json
import threading
import time
from pathlib import Path

import pytest

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config
from alibi.ui.server import Dashboard

BUNDLES = Path(__file__).resolve().parents[1] / "examples" / "bundles"
BUNDLE = "running_example"


@pytest.fixture
def dash(tmp_path):
    dashboard = Dashboard([BUNDLES], tmp_path / "ui", Options(load_config()), simulated_root=BUNDLES)
    thread = threading.Thread(target=dashboard.serve_forever, daemon=True)
    thread.start()
    yield dashboard
    dashboard.stop()
    thread.join(5)


def call(dash, method, path, body=None, **headers):
    conn = http.client.HTTPConnection("127.0.0.1", dash.port, timeout=30)
    if body is not None:
        headers.setdefault("Content-Type", "application/json")
    conn.request(method, path, json.dumps(body) if body is not None else None, headers)
    reply = conn.getresponse()
    data = reply.read()
    conn.close()
    if reply.headers.get_content_type() == "application/json":
        return reply.status, json.loads(data)
    return reply.status, data


def run(dash, **body):
    status, started = call(dash, "POST", "/api/runs", {"bundle": BUNDLE, **body})
    assert status == 201
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        _, progress = call(dash, "GET", f"/api/runs/{started['id']}?after=0")
        if progress["state"] != "running":
            assert progress["state"] == "done", progress.get("error")
            return started["id"], progress
        time.sleep(0.05)
    raise AssertionError("the run did not finish")


def digest(folder: Path) -> str:
    h = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        h.update(str(path.relative_to(folder)).encode() + path.read_bytes())
    return h.hexdigest()


def test_page_and_overview(dash):
    status, page = call(dash, "GET", "/")
    assert status == 200 and b"Alibi" in page
    for asset in ("/app.js", "/app.css", "/sans.woff2", "/mono.woff2"):
        assert call(dash, "GET", asset)[0] == 200
    _, overview = call(dash, "GET", "/api/overview")
    assert overview["model"] is None
    listed = {b["id"]: b for b in overview["bundles"]}
    assert set(listed) == {p.name for p in BUNDLES.iterdir() if p.is_dir()}
    assert all(b["simulated"] for b in listed.values())
    assert listed[BUNDLE]["signal"]["metric"]


def test_preview_counts_the_loudest_log(dash):
    _, preview = call(dash, "GET", f"/api/bundles/{BUNDLE}")
    logs = (BUNDLES / BUNDLE / "logs").glob("*.log")
    assert preview["loudest"]["count"] == max(p.read_text().count(" ERROR ") for p in logs) > 0
    assert call(dash, "GET", "/api/bundles/..%2Ftruth")[0] == 404


def test_dashboard_gives_the_same_answer_as_the_command_line(dash, tmp_path):
    _, progress = run(dash)
    expected = investigate(BUNDLES / BUNDLE, tmp_path / "cli", Options(load_config())).model_dump(mode="json")
    shown = progress["package"]
    for field in ("verdict", "root_cause", "confidence", "suspects", "causal_chain"):
        assert shown[field] == expected[field]
    assert shown["replay"]["per_suspect"] == expected["replay"]["per_suspect"]
    assert progress["steps"][-1]["action"] == "written"
    assert progress["history"]["points"]
    assert progress["path"][0] == shown["root_cause"]["component"]


def test_typed_description_leaves_the_bundle_alone(dash):
    before = digest(BUNDLES / BUNDLE)
    _, progress = run(dash, description="On time share for CHN dropped this morning")
    assert digest(BUNDLES / BUNDLE) == before
    signal = progress["package"]["incident"]["signal"]
    assert signal["evidence_id"] == "signal.txt"
    assert signal["segment"] == "CHN"


def test_review_is_kept_apart_from_the_package(dash):
    run_id, _ = run(dash)
    folder = dash.out / run_id
    before = (folder / "package.json").read_bytes()
    path = f"/api/runs/{run_id}/review"
    assert call(dash, "POST", path, {"decision": "apply_fix", "reviewer": "A"})[0] == 400
    assert call(dash, "POST", path, {"decision": "approve", "reviewer": " "})[0] == 400
    assert not (folder / "review.json").exists()
    status, review = call(dash, "POST", path, {"decision": "approve", "reviewer": "A. Reviewer", "note": "ok"})
    assert status == 200 and review["applied"] is False
    assert json.loads((folder / "review.json").read_text())["decided_by"] == "A. Reviewer"
    assert (folder / "package.json").read_bytes() == before
    for name in ("report.html", "package.json", "trace.jsonl"):
        assert call(dash, "GET", f"/runs/{run_id}/{name}")[0] == 200
    assert call(dash, "GET", f"/runs/{run_id}/review.json")[0] == 404


def test_other_sites_and_other_files_are_refused(dash):
    assert call(dash, "GET", "/api/overview", Host="evil.example")[0] == 403
    assert call(dash, "POST", "/api/runs", {"bundle": BUNDLE}, Origin="https://evil.example")[0] == 403
    assert call(dash, "POST", "/api/runs", {"bundle": BUNDLE}, **{"Content-Type": "text/plain"})[0] == 415
    assert call(dash, "POST", "/api/runs", {"bundle": "../../etc"})[0] == 404
    assert call(dash, "POST", "/api/runs", {"bundle": BUNDLE, "description": "x" * 1001})[0] == 400
    for path in ("/../session.py", "/static/index.html", "/runs/run-1/report.html", "/runs/../package.json", "/api/runs/nope"):
        assert call(dash, "GET", path)[0] == 404


def test_one_investigation_at_a_time(dash):
    dash._busy.acquire()
    try:
        assert call(dash, "POST", "/api/runs", {"bundle": BUNDLE})[0] == 409
    finally:
        dash._busy.release()


def test_a_broken_run_is_reported_and_frees_the_dashboard(dash, monkeypatch):
    def broken(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr("alibi.ui.session.Run", broken)
    _, started = call(dash, "POST", "/api/runs", {"bundle": BUNDLE})
    session = dash.session(started["id"])
    deadline = time.monotonic() + 5
    while session.state == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
    assert call(dash, "GET", f"/api/runs/{started['id']}")[1]["error"] == "RuntimeError: boom"
    monkeypatch.undo()
    run(dash)
