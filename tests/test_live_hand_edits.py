"""The live platform after someone edits or deletes its files by hand: a run fails visibly, and reset brings it back."""

from __future__ import annotations

import json
import shutil
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config
from live import platform as live_platform
from live.platform import CONFIG, STEPS, Platform
from live.server import Live

NOW = datetime(2026, 11, 26, 18, tzinfo=UTC)
FILES = (*STEPS, CONFIG, "lineage.yaml", "services.yaml", "README.md")


@pytest.fixture
def live(tmp_path: Path) -> Iterator[Live]:
    p = Platform(tmp_path / "platform", NOW)
    p.start()
    p.tick()
    server = Live(p, 0, 3600, None)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.stop()


def _call(live: Live, path: str, body: dict | None = None) -> tuple[int, str]:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"{live.url}{path}", data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return reply.status, reply.read().decode()
    except urllib.error.HTTPError as refused:
        return refused.code, refused.read().decode()


def _run_fails(live: Live, job: str, words: str) -> None:
    live.step()
    p = live.platform
    assert live.problem is None
    failed = [r for r in p.runs if r["status"] == "failed"]
    assert failed and failed[-1]["job"] == job and words in failed[-1]["error"]
    assert any(words in row["message"] for row in p.logs[job] if row["severity"] == "ERROR")
    assert p.open_alert and p.open_alert.body["alerts"][0]["labels"]["job"] == job
    assert _call(live, "api/state")[0] == 200


def _reset_works(live: Live) -> None:
    status, text = _call(live, "api/restore", {})
    assert status == 200, text
    live.step()
    assert live.problem is None and live.platform.open_alert is None
    assert live.platform.healthy_files() == {}
    assert _call(live, "api/state")[0] == 200


def _write(p: Platform, path: str, text: str | None) -> None:
    if text is None:
        (p.repo / path).unlink()
    else:
        (p.repo / path).write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    ("path", "text", "job", "words"),
    [
        (STEPS[0], None, "scan_loader", "file not found"),
        (STEPS[1], "SELEC nothing;", "scan_parser", "syntax error"),
        (STEPS[2], "", "on_time_kpi", "did not create"),
        (STEPS[2], "CREATE TABLE on_time_kpi AS SELECT 'x' AS hub, 'y' AS on_time_rate;", "on_time_kpi", "no on_time_rate"),
        (CONFIG, None, "scan_loader", "file not found"),
        (CONFIG, "settings: [\n", "scan_loader", "invalid YAML"),
        (CONFIG, "- a\n- b\n", "scan_loader", "no settings"),
        (CONFIG, "settings: 5\n", "scan_loader", "no settings"),
        (CONFIG, "settings:\n  grace_min: 30\n", "scan_loader", "is missing"),
        (CONFIG, "settings:\n  late_scan_window_min: soon\n  grace_min: 30\n", "scan_loader", "whole number"),
        (CONFIG, "settings:\n  late_scan_window_min: 0\n  grace_min: 30\n", "scan_loader", "must be from"),
        (CONFIG, "settings:\n  late_scan_window_min: -5\n  grace_min: 30\n", "scan_loader", "must be from"),
        (CONFIG, "settings:\n  late_scan_window_min: 60\n  grace_min: 999999999999999999999\n", "on_time_kpi", "must be from"),
    ],
)
def test_a_broken_file_fails_the_run_and_reset_works(live: Live, path: str, text: str | None, job: str, words: str) -> None:
    _write(live.platform, path, text)
    _run_fails(live, job, words)
    _reset_works(live)


@pytest.mark.parametrize("path", FILES)
def test_reset_brings_back_a_deleted_file(live: Live, path: str) -> None:
    _write(live.platform, path, None)
    assert path in live.platform.healthy_files()
    live.step()
    assert live.problem is None
    _reset_works(live)


@pytest.mark.parametrize("path", [STEPS[0], CONFIG])
def test_reset_works_before_the_edit_has_run(live: Live, path: str) -> None:
    _write(live.platform, path, None)
    _reset_works(live)


@pytest.mark.parametrize("damage", [".git", "sql", "."])
def test_reset_works_after_a_folder_is_deleted(live: Live, damage: str) -> None:
    shutil.rmtree(live.platform.repo / damage)
    live.step()
    assert _call(live, "api/state")[0] == 200
    _reset_works(live)


def test_reset_works_with_a_folder_or_a_link_in_place_of_a_file(live: Live, tmp_path: Path) -> None:
    repo = live.platform.repo
    outside = tmp_path / "outside.txt"
    outside.write_text("not ours")
    (repo / STEPS[0]).unlink()
    (repo / STEPS[0]).mkdir()
    (repo / STEPS[1]).unlink()
    (repo / STEPS[1]).symlink_to(outside)
    status, text = _call(live, f"api/files/{STEPS[1]}")
    assert status == 404 and "not ours" not in text
    live.step()
    _reset_works(live)
    assert outside.read_text() == "not ours"


def test_reset_works_after_a_leftover_git_lock(live: Live) -> None:
    (live.platform.repo / ".git" / "index.lock").write_text("")
    _write(live.platform, CONFIG, "nonsense: true\n")
    _reset_works(live)


def test_buttons_answer_when_files_are_gone(live: Live) -> None:
    _write(live.platform, CONFIG, None)
    _write(live.platform, STEPS[1], None)
    for fault in ("window", "timestamps"):
        status, text = _call(live, "api/break", {"fault": fault})
        assert status == 400 and "put everything back" in json.loads(text)["error"]
    assert _call(live, f"api/files/{CONFIG}")[0] == 404
    assert _call(live, "api/break", {"fault": []})[0] == 400
    shutil.rmtree(live.platform.repo / "sql")
    assert _call(live, "api/edit", {"path": STEPS[0], "text": "SELECT 1;"})[0] == 200
    _reset_works(live)


def test_an_endless_query_is_stopped(live: Live, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live_platform, "STEP_SECONDS", 0.5)
    endless = "CREATE TABLE scans_landed AS SELECT COUNT(*) AS n FROM range(100000000) a, range(100000000) b;"
    _write(live.platform, STEPS[0], endless)
    _run_fails(live, "scan_loader", "was stopped")
    _reset_works(live)


@pytest.mark.parametrize(
    ("path", "text"),
    [(STEPS[0], None), (CONFIG, None), (CONFIG, "settings:\n  late_scan_window_min: soon\n  grace_min: 30\n")],
)
def test_the_evidence_of_a_broken_file_can_be_investigated(live: Live, tmp_path: Path, path: str, text: str | None) -> None:
    _write(live.platform, path, text)
    live.step()
    assert live.platform.open_alert
    root = tmp_path / "evidence"
    for name, data in live.platform.open_alert.evidence.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    package = investigate(root, tmp_path / "out", Options(config=load_config(), provider=None))
    print(package.confidence["level"], package.root_cause and package.root_cause.summary)
