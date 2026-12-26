"""The live platform: a person breaks it, its alert starts Alibi, and Alibi names what was broken."""

from __future__ import annotations

import json
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config
from alibi.report.package import Package
from alibi.ui.server import Dashboard
from live.faults import FAULTS, noise, repair_outside
from live.platform import Platform
from live.server import Live

NOW = datetime(2026, 11, 26, 18, tzinfo=UTC)


@pytest.fixture
def platform(tmp_path: Path) -> Platform:
    p = Platform(tmp_path / "platform", NOW)
    p.start()
    noise(p, True)
    p.tick()
    assert p.open_alert is None, "the harmless errors must not raise an alert"
    return p


def _answer(p: Platform, tmp_path: Path, name: str = "x") -> Package:
    p.tick()
    assert p.open_alert, "nothing was noticed"
    root = tmp_path / name / "evidence"
    for path, data in p.open_alert.evidence.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    return investigate(root, tmp_path / name / "out", Options(config=load_config(), provider=None))


CAUSES = {
    "timestamps": ("Parser: simplify timestamp handling", "PROVEN"),
    "window": ("Loader: finish faster by waiting less for late scans", "PROVEN"),
    "sign": ("On-time rule: match the wording of the contract", "PROVEN"),
    "partner": ("Scan feed 3.0", "SUPPORTED"),
    "access": ("SetIamPolicy", "SUPPORTED"),
}


@pytest.mark.parametrize("fault", FAULTS)
def test_alibi_names_each_fault_and_a_person_can_repair_it(platform: Platform, tmp_path: Path, fault: str) -> None:
    FAULTS[fault].cause(platform)
    pkg = _answer(platform, tmp_path)
    summary, level = CAUSES[fault]
    assert pkg.root_cause and summary in pkg.root_cause.summary
    assert pkg.confidence["level"] == level
    patch = tmp_path / "x" / "out" / "proposed_fix.patch"
    assert patch.exists() == (level == "PROVEN")
    if patch.exists():
        subprocess.run(["git", "-C", str(platform.repo), "apply", str(patch)], check=True)
    else:
        assert repair_outside(platform)
    platform.tick()
    assert platform.open_alert is None


@pytest.mark.parametrize(
    ("path", "old", "new"),
    [
        ("sql/03_on_time.sql", "SELECT p.hub", "SELECT p.hubb"),  # a job stops with an error
        ("sql/02_parse.sql", "SELECT parcel_id", "SELEC parcel_id"),  # it does not even parse
        ("sql/02_parse.sql", "'DELIVERED'", "'PICKUP'"),  # every number looks too good
        ("config/pipeline.yaml", "grace_min: 30", "grace_min: -200"),
    ],
)
def test_an_edit_that_nobody_planned_for_is_proven_too(platform: Platform, tmp_path: Path, path: str, old: str, new: str) -> None:
    text = platform.read(path)
    assert old in text
    (platform.repo / path).write_text(text.replace(old, new))
    pkg = _answer(platform, tmp_path)
    assert pkg.root_cause and path in pkg.root_cause.summary
    assert pkg.confidence["level"] == "PROVEN"
    assert pkg.recommendation.rehearsal.status == "passed"


def test_a_repair_from_earlier_is_not_blamed_for_the_next_fault(platform: Platform, tmp_path: Path) -> None:
    for fault in ("timestamps", "window"):
        FAULTS[fault].cause(platform)
        pkg = _answer(platform, tmp_path, fault)
        assert pkg.root_cause and CAUSES[fault][0] in pkg.root_cause.summary
        platform.commit("Put the pipeline back", platform.healthy_files())
        platform.tick()
        assert platform.open_alert is None


def test_one_commit_that_touches_two_files_is_undone_as_a_whole(platform: Platform, tmp_path: Path) -> None:
    for path, old, new in (
        ("sql/02_parse.sql", "INTERVAL 330 MINUTE", "INTERVAL 30 MINUTE"),
        ("config/pipeline.yaml", "late_scan_window_min: 60", "late_scan_window_min: 3"),
    ):
        (platform.repo / path).write_text(platform.read(path).replace(old, new))
    pkg = _answer(platform, tmp_path)
    assert pkg.root_cause and "sql/02_parse.sql" in pkg.root_cause.summary and "pipeline.yaml" in pkg.root_cause.summary
    assert pkg.confidence["level"] == "PROVEN"
    subprocess.run(["git", "-C", str(platform.repo), "apply", str(tmp_path / "x" / "out" / "proposed_fix.patch")], check=True)
    platform.tick()
    assert platform.open_alert is None and platform.healthy_files() == {}


def test_a_repair_does_not_slip_into_the_next_commit(both: tuple[Live, Dashboard, list]) -> None:
    live, _, _ = both
    p = live.platform
    (p.repo / "sql/02_parse.sql").write_text(p.read("sql/02_parse.sql") + "-- looked at\n")
    _call(f"{live.url}api/break", {"fault": "window"})
    assert p.git("show", "--format=", "--name-only", "HEAD").split() == ["config/pipeline.yaml"]
    assert p.git("show", "--format=", "--name-only", "HEAD~1").split() == ["sql/02_parse.sql"]


def test_the_second_partner_change_is_not_confused_with_the_first(platform: Platform, tmp_path: Path) -> None:
    FAULTS["partner"].cause(platform)
    _answer(platform, tmp_path, "first")
    repair_outside(platform)
    for _ in range(3):
        platform.tick()
    FAULTS["partner"].cause(platform)
    pkg = _answer(platform, tmp_path, "second")
    assert pkg.root_cause and pkg.root_cause.suspect_id == platform.partner_news[-1]["id"]
    assert pkg.confidence["level"] == "SUPPORTED"


def test_a_permission_lost_twice_is_as_clear_as_the_first_time(platform: Platform, tmp_path: Path) -> None:
    FAULTS["access"].cause(platform)
    _answer(platform, tmp_path, "first")
    repair_outside(platform)
    for _ in range(3):
        platform.tick()
    FAULTS["access"].cause(platform)
    pkg = _answer(platform, tmp_path, "second")
    assert pkg.root_cause and pkg.root_cause.suspect_id == platform.audit[-1]["insertId"]
    assert pkg.confidence["level"] == "SUPPORTED"


def test_a_broken_settings_file_stops_the_job_and_not_the_platform(platform: Platform, tmp_path: Path) -> None:
    (platform.repo / "config/pipeline.yaml").write_text("settings:\n  grace_min: [30\n")
    pkg = _answer(platform, tmp_path)
    assert pkg.root_cause and "pipeline.yaml" in pkg.root_cause.summary


def test_the_evidence_does_not_name_the_fault(platform: Platform) -> None:
    FAULTS["partner"].cause(platform)
    platform.tick()
    assert platform.open_alert
    everything = b"\n".join(platform.open_alert.evidence.values()).lower()
    for giveaway in (b"root cause", b"root_cause", b"fault", b"judge", b"decoy"):
        assert giveaway not in everything


def _call(url: str, body: dict | None = None, method: str | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(request, timeout=10) as reply:
        return json.load(reply)


@pytest.fixture
def both(platform: Platform, tmp_path: Path) -> Iterator[tuple[Live, Dashboard, list]]:
    live = Live(platform, 0, 3600, None)
    events: list = []
    dash = Dashboard(
        [],
        tmp_path / "runs",
        Options(config=load_config(), provider=None),
        source=f"{live.url}evidence",
        on_event=lambda what, about: events.append((what, about)),
    )
    live.alert_to = f"{dash.url}alert"
    for server in (live, dash):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield live, dash, events
    live.stop()
    dash.stop()


def test_an_alert_starts_the_investigation_by_itself(both: tuple[Live, Dashboard, list]) -> None:
    live, dash, events = both
    _call(f"{live.url}api/break", {"fault": "timestamps"})
    live.step()
    end = time.monotonic() + 30
    while not any(what == "done" for what, _ in events) and time.monotonic() < end:
        time.sleep(0.05)
    session = events[-1][1]
    assert session.state == "done", session.error
    assert CAUSES["timestamps"][0] in session.package["root_cause"]["summary"]
    state = _call(f"{live.url}api/state")
    assert state["alert"]["told"] == "sent" and state["reads"] > 10 and state["refused_writes"] == 0
    _call(f"{dash.url}alert", {"alerts": [{"generatorURL": "http://example.com/evidence"}]})  # a repeat, with a trick
    time.sleep(0.3)
    assert len(dash.sessions) == 1


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_the_evidence_address_refuses_writes(both: tuple[Live, Dashboard, list], method: str) -> None:
    live, _, _ = both
    with pytest.raises(urllib.error.HTTPError) as refused:
        _call(f"{live.url}evidence/", {}, method)
    assert refused.value.code == 405
    assert _call(f"{live.url}api/state")["refused_writes"] == 1


def test_only_pipeline_files_can_be_edited(both: tuple[Live, Dashboard, list]) -> None:
    live, _, _ = both
    with pytest.raises(urllib.error.HTTPError):
        _call(f"{live.url}api/edit", {"path": "../outside.sql", "text": "x"})


def test_the_agent_does_not_import_the_platform() -> None:
    for path in (Path(__file__).parents[1] / "alibi").rglob("*.py"):
        text = path.read_text()
        assert "import live" not in text and "from live" not in text, path
