"""Stage 3: undo/inject, contribution shares, pairs, fidelity, and the confidence table."""

from __future__ import annotations

import shutil
from pathlib import Path

import yaml

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config
from alibi.diagnose.confidence import level_for
from alibi.investigate.suspects import Check, Suspect
from alibi.replay.runner import ReplayResult, SuspectReplay
from simulator.generate import Spec, generate


def _suspect(**checks: str) -> Suspect:
    s = Suspect("S1", "commit", "change", "c", "c", None, None, "x", ["e#L1"])
    s.checks = {k: Check(v, k) for k, v in checks.items()}
    return s


def _replay(undo: float, inject: float, faithful: bool = True) -> ReplayResult:
    r = ReplayResult("complete", "", faithful=faithful)
    r.per_suspect = [SuspectReplay("S1", "revert_sql", "t", 0, 0, undo, inject, undo >= 0.8 and inject >= 0.8)]
    return r


def test_confidence_table() -> None:
    ok = {"timing": "for", "lineage": "for", "output": "for", "control": "unknown"}
    assert level_for(_suspect(**ok), _replay(0.9, 0.85), 0.8).level == "PROVEN"
    assert level_for(_suspect(**ok), _replay(0.9, 0.7), 0.8).level == "UNKNOWN"  # replayed and only partly explains
    assert level_for(_suspect(**ok), _replay(0.9, 0.9, faithful=False), 0.8).level == "SUSPECTED"
    assert level_for(_suspect(**(ok | {"control": "for"})), ReplayResult("not_available", ""), 0.8).level == "SUPPORTED"
    assert level_for(_suspect(**ok), ReplayResult("not_available", ""), 0.8).level == "SUSPECTED"
    assert level_for(_suspect(**(ok | {"timing": "against"})), ReplayResult("not_available", ""), 0.8).level == "UNKNOWN"
    assert level_for(_suspect(**(ok | {"lineage": "unknown"})), ReplayResult("not_available", ""), 0.8).level == "UNKNOWN"
    assert level_for(None, ReplayResult("not_available", ""), 0.8).level == "UNKNOWN"


def test_threshold_comes_from_config_only(run_once) -> None:
    pkg, _ = run_once("running_example")
    assert pkg.replay.threshold == load_config().confidence.replay_threshold == 0.8


def test_two_contributing_faults_proven_as_a_pair(tmp_path: Path) -> None:
    generate([Spec("pair", 601, "config_window", ("consumer_deploy",), second_fault="api_throttle_major")], tmp_path)
    pkg = investigate(tmp_path / "bundles" / "pair", tmp_path / "o", Options(config=load_config()))
    import json

    truth = json.loads((tmp_path / "truth" / "pair.json").read_text())
    assert not any(r.passes for r in pkg.replay.per_suspect), "neither fault alone explains the symptom"
    assert any(p.get("passes") for p in pkg.replay.pairs)
    assert pkg.confidence["level"] == "PROVEN"
    named = {pkg.root_cause.suspect_id, *pkg.confidence["joint_with"]}
    assert named == set(truth["root_cause_ids"])
    shares = {r.suspect_id: (r.undo_recovery, r.inject_recreation) for r in pkg.replay.per_suspect}
    assert all(0.1 < u < 0.8 for u, _ in (shares[i] for i in truth["root_cause_ids"]))


def test_unfaithful_replay_does_not_prove(bundles: Path, tmp_path: Path) -> None:
    b = tmp_path / "b"
    shutil.copytree(bundles / "running_example", b)
    sig = (b / "signal.json").read_text().replace('"value": ', '"value": 0.0001 + 0 * ')
    (b / "signal.json").write_text(sig.replace("0.0001 + 0 * ", '0.6, "_orig": '))
    pkg = investigate(b, tmp_path / "o", Options(config=load_config()))
    assert pkg.replay.status == "unfaithful"
    assert pkg.confidence["level"] != "PROVEN"
    assert any(m["item"] == "faithful replay" for m in pkg.missing_evidence)


def test_manifest_escaping_bundle_fails_safely(bundles: Path, tmp_path: Path) -> None:
    b = tmp_path / "b"
    shutil.copytree(bundles / "running_example", b)
    (tmp_path / "evil.sql").write_text("CREATE TABLE x AS SELECT 1;")
    m = yaml.safe_load((b / "replay" / "manifest.yaml").read_text())
    m["pipeline"][0] = "../../evil.sql"
    (b / "replay" / "manifest.yaml").write_text(yaml.safe_dump(m))
    pkg = investigate(b, tmp_path / "o", Options(config=load_config()))
    assert pkg.replay.status == "failed" and "AccessDenied" in pkg.replay.detail
    assert pkg.confidence["level"] != "PROVEN"


def test_malicious_sql_in_replay_material_is_blocked(bundles: Path, tmp_path: Path) -> None:
    b = tmp_path / "b"
    shutil.copytree(bundles / "running_example", b)
    p = next((b / "replay" / "sql").glob("ingest.sql"))
    p.write_text("COPY (SELECT 1) TO '/tmp/alibi_pwned.csv';\n" + p.read_text())
    pkg = investigate(b, tmp_path / "o", Options(config=load_config()))
    assert pkg.replay.status == "failed"
    assert not Path("/tmp/alibi_pwned.csv").exists()


def test_replay_skipped_when_it_cannot_separate(bundles: Path, tmp_path: Path) -> None:
    b = tmp_path / "b"
    shutil.copytree(bundles / "running_example", b)
    m = yaml.safe_load((b / "replay" / "manifest.yaml").read_text())
    for entry in m["changes"]:
        entry["change_id"] = "no-such-change"
    (b / "replay" / "manifest.yaml").write_text(yaml.safe_dump(m))
    pkg = investigate(b, tmp_path / "o", Options(config=load_config()))
    assert pkg.replay.status == "skipped"
    assert pkg.confidence["level"] in ("SUPPORTED", "SUSPECTED", "UNKNOWN")


def test_no_replay_flag_disables_replay(bundles: Path, tmp_path: Path) -> None:
    pkg = investigate(bundles / "running_example", tmp_path / "o", Options(config=load_config(), use_replay=False))
    assert pkg.replay.status == "not_run" and pkg.mode == "reduced_no_llm_no_replay"
    assert pkg.confidence["level"] != "PROVEN"
