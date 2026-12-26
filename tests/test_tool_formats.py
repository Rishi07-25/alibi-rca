"""Bundles in the formats of real tools: the readers, the frozen sets, and that nothing from a bundle is ever run."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from alibi.agent import Options
from alibi.api import investigate
from alibi.bundle import formats
from alibi.bundle.loader import load_bundle
from alibi.config import load_config
from alibi.gateway import LocalDirAdapter, ReadOnlyGateway
from alibi.gateway.masking import Masker
from evaluation.tool_formats.run import HERE, check_frozen, score

CASES = [(s, p.stem) for s in ("v1", "v2") for p in sorted((HERE / s / "truth").glob("*.json"))]


@pytest.mark.parametrize("name", ["v1", "v2"])
def test_the_sets_are_frozen(name: str) -> None:
    root = HERE / name
    assert check_frozen(root) == json.loads((root / "FROZEN.json").read_text())["sha256"]


@pytest.mark.parametrize(("name", "incident"), CASES)
def test_named_cause_is_right(name: str, incident: str, tmp_path: Path) -> None:
    truth = json.loads((HERE / name / "truth" / f"{incident}.json").read_text())
    row = score(investigate(HERE / name / "bundles" / incident, tmp_path, Options(config=load_config())), truth)
    assert row["right"], row


def _load(tmp_path: Path, files: dict[str, str]):
    root = tmp_path / "b"
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return load_bundle(ReadOnlyGateway(LocalDirAdapter(root)), "b")


def test_workflow_files_are_parsed_and_never_run(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    source = f"open({str(marker)!r}, 'w').write('x')\na = Op(task_id='first')\nb = Op(task_id='second')\na >> [b, c]\nd << b\n"
    b = _load(tmp_path, {"dags/flow.py": source})
    assert {(u, d) for u, d, _ in b.lineage} == {("first", "second"), ("first", "c"), ("second", "d")}
    assert not marker.exists()


def test_sql_lineage_ignores_ctes_and_comments() -> None:
    sql = (
        "-- from nowhere\nCREATE TABLE mart.out AS WITH x AS (SELECT * FROM raw.a) SELECT * FROM x JOIN {{ ref('b') }} USING (id)"
    )
    assert set(formats.sql_edges("step", sql)) == {("raw.a", "step"), ("b", "step"), ("step", "mart.out")}


def test_given_lineage_wins_over_lineage_read_from_code(tmp_path: Path) -> None:
    b = _load(tmp_path, {"lineage.txt": "a -> b\n", "q.sql": "CREATE TABLE z AS SELECT * FROM y"})
    assert [(u, d) for u, d, _ in b.lineage] == [("a", "b")]


def test_audit_reads_are_not_changes(tmp_path: Path) -> None:
    rows = [
        {"timestamp": "2026-01-01T00:00:00Z", "protoPayload": {"methodName": "storage.buckets.get", "resourceName": "x/y"}},
        {"timestamp": "2026-01-01T00:01:00Z", "protoPayload": {"methodName": "SetIamPolicy", "resourceName": "x/y"}},
    ]
    b = _load(tmp_path, {"audit.json": json.dumps(rows)})
    assert [c.summary for c in b.changes] == ["SetIamPolicy on x/y"]


def test_a_new_error_is_not_a_false_alarm_when_the_logs_start_too_late(tmp_path: Path) -> None:
    logs = [{"timestamp": "2026-01-01T10:00:00Z", "level": "ERROR", "service": "loader", "message": "disk quota reached"}]
    signal = {"alert": "loader unhappy", "service": "loader", "timestamp": "2026-01-01T10:20:00Z"}
    root = tmp_path / "b"
    root.mkdir()
    (root / "signal.json").write_text(json.dumps(signal))
    (root / "logs.jsonl").write_text(json.dumps(logs[0]) + "\n")
    assert investigate(root, tmp_path / "o", Options(config=load_config())).verdict == "incident"


def test_resource_addresses_are_not_masked_but_home_addresses_are() -> None:
    m = Masker()
    assert m.mask('"address": "google_pubsub_subscription.orders"') == '"address": "google_pubsub_subscription.orders"'
    assert "12 Lake Road" not in m.mask('"address": "12 Lake Road, Chennai"')


def test_version_history_gives_the_version_to_go_back_to(tmp_path: Path) -> None:
    rows = [
        {"app": "svc", "revision": "1.0.0", "deployedAt": "2026-01-01T00:00:00Z"},
        {"app": "svc", "revision": "1.1.0", "deployedAt": "2026-01-02T00:00:00Z"},
    ]
    b = _load(tmp_path, {"releases.json": json.dumps(rows)})
    assert (b.changes[1].before, b.changes[1].after) == ("1.0.0", "1.1.0")
