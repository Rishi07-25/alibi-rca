"""Level 2: a recommended action with justification, risks, impact, validation and rollback, rehearsed and not applied."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config
from alibi.remediate.adapt import infer_adapter
from alibi.remediate.patch import new_file_patch, remove_file_patch, reverse_diff, text_patch
from alibi.remediate.rehearse import Stage
from alibi.replay.runner import Artifact, ReplayKit

CASES = ["running_example", "t_pii", "t_missing", "t_seasonal", "t_maintenance", "t_auth", "t_no_replay", "t_provider"]


@pytest.mark.parametrize("name", CASES)
def test_recommendation_is_complete_and_cited(run_once, name: str) -> None:
    pkg, out = run_once(name)
    rec = pkg.recommendation
    known = {e.id for e in pkg.evidence}
    cited = _ids(json.loads(rec.model_dump_json()))
    assert set(cited) <= known, "every evidence ID in the recommendation is in the package"
    assert rec.headline and rec.justification and all(j.evidence_ids for j in rec.justification if rec.actions)
    assert rec.risks and rec.risk_level.factors and rec.impact.summary and rec.impact.if_nothing_is_done
    assert rec.rollback.returns_to
    if rec.actions:
        assert {v.when for v in rec.validation} >= {"after the change", "for the next day"}
        assert all(a.steps and a.evidence_ids for a in rec.actions)
        assert rec.rollback.steps
    assert "PROPOSED, NOT APPLIED" in (out / "report.html").read_text()


def _ids(node) -> list[str]:
    if isinstance(node, dict):
        own = [node["evidence_id"]] if isinstance(node.get("evidence_id"), str) else []
        return own + list(node.get("evidence_ids") or []) + [i for v in node.values() for i in _ids(v)]
    return [i for v in node for i in _ids(v)] if isinstance(node, list) else []


def test_fix_is_the_cause_not_the_loudest_suspect(run_once) -> None:
    pkg, out = run_once("running_example")
    rec = pkg.recommendation
    assert rec.decision == "make_change" and [a.fixes for a in rec.actions] == [pkg.root_cause.suspect_id]
    assert rec.rehearsal.status == "passed" and rec.rehearsal.recovery >= rec.rehearsal.threshold
    assert rec.rehearsal.clears_alert and not any(t.rows_made_worse for t in rec.rehearsal.tables)
    loudest = max(pkg.suspects, key=lambda s: s.loudness)
    instead = next(a for a in rec.alternatives if a.fixes == loudest.id)
    assert instead.recovery < 0.1
    patch = (out / "proposed_fix.patch").read_text()
    assert patch.startswith("PROPOSED, NOT APPLIED") and rec.actions[0].patch in patch


def test_waiting_for_a_provider_is_not_called_a_failed_rehearsal(run_once) -> None:
    rec = run_once("t_provider")[0].recommendation
    assert rec.decision == "wait" and rec.rehearsal.status == "not_possible"
    assert not any("rehears" in f for f in rec.risk_level.factors), "there is no change to rehearse"
    assert rec.risk_level.level != "HIGH"


def test_no_change_is_proposed_without_a_cause(run_once) -> None:
    for name, decision in (("t_missing", "investigate_more"), ("t_seasonal", "no_change"), ("t_maintenance", "no_change")):
        pkg, out = run_once(name)
        assert pkg.recommendation.decision == decision and pkg.recommendation.actions == []
        assert pkg.recommendation.next_steps and pkg.recommendation.risk_level.level == "NONE"
        assert not list(out.glob("*.patch"))


def test_unproven_cause_is_never_low_risk_or_unconditional(run_once) -> None:
    for name in ("t_auth", "t_no_replay"):
        pkg, _ = run_once(name)
        rec = pkg.recommendation
        assert pkg.confidence["level"] in ("SUPPORTED", "SUSPECTED")
        assert rec.rehearsal.status == "not_possible" and rec.risk_level.level in ("MEDIUM", "HIGH")
        assert any("not proven" in c or "First confirm" in c for c in rec.conditions)


def test_pass_mark_never_asks_for_more_than_the_rehearsal_gave(run_once) -> None:
    pkg, _ = run_once("running_example")
    watch = next(v for v in pkg.recommendation.validation if v.check.startswith("Watch"))
    asked = float(watch.pass_if.split()[2])
    assert asked <= pkg.recommendation.rehearsal.metric_after


def test_bundle_is_untouched_by_the_recommendation(bundles: Path, tmp_path: Path) -> None:
    bundle = tmp_path / "b"
    shutil.copytree(bundles / "running_example", bundle)
    before = {p: p.read_bytes() for p in bundle.rglob("*") if p.is_file()}
    investigate(bundle, tmp_path / "o", Options(config=load_config()))
    assert before == {p: p.read_bytes() for p in bundle.rglob("*") if p.is_file()}


# --- patches: text that git accepts ---------------------------------------------------------------------------


def _git(folder: Path, *args: str, patch: str | None = None) -> None:
    subprocess.run(["git", *args], cwd=folder, input=patch, text=True, check=True, capture_output=True)


def test_patches_apply_and_undo_each_other(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    old = "".join(f"line {i}\n" for i in range(1, 30))
    new = old.replace("line 7\n", "line seven\nextra\n").replace("line 20\n", "")
    file = tmp_path / "pkg" / "a.txt"
    file.parent.mkdir()
    file.write_text(new)
    change = text_patch("pkg/a.txt", old, new)
    undo = reverse_diff(change)
    note = "PROPOSED, NOT APPLIED. text above a diff is skipped\n\n"
    _git(tmp_path, "apply", patch=note + undo)
    assert file.read_text() == old
    _git(tmp_path, "apply", patch=note + reverse_diff(undo))
    assert file.read_text() == new
    _git(tmp_path, "apply", patch=new_file_patch("sql/x.sql", "SELECT 1;\n"))
    assert (tmp_path / "sql" / "x.sql").read_text() == "SELECT 1;\n"
    _git(tmp_path, "apply", patch=remove_file_patch("sql/x.sql", "SELECT 1;\n"))
    assert not (tmp_path / "sql" / "x.sql").exists()


def test_reverse_diff_refuses_what_is_not_a_diff() -> None:
    assert reverse_diff("just some words\n- not a diff\n") is None


# --- adapters: exact or nothing -------------------------------------------------------------------------------

OLD = "id,code,at\n1,A,2026-11-02 05:10:00\n2,B,2026-11-02 06:10:00\n3,A,2026-11-13 07:10:00\n"


def test_adapter_covers_codes_dates_and_renamed_columns() -> None:
    adapter, _ = infer_adapter("feed", OLD, OLD.replace(",A,", ", a ,"))
    assert adapter and "TRIM" in adapter.sql
    adapter, _ = infer_adapter("feed", OLD, OLD.replace("code", "status"))
    assert adapter and '"status" AS "code"' in adapter.sql
    adapter, _ = infer_adapter("feed", OLD, OLD.replace("2026-11-13 07:10:00", "13/11/2026 07:10:00"))
    assert adapter and "%d/%m/%Y" in adapter.sql


def test_adapter_refuses_to_guess() -> None:
    assert infer_adapter("feed", OLD, OLD.replace(",A,", ",17,"))[0] is None, "a new code with no exact match"
    spread = "id,at\n" + "".join(f"{i},2026-0{i}-0{i + 1} 00:00:00\n" for i in range(1, 9))
    unclear = spread.replace("2026-02-03", "03/02/2026")
    assert infer_adapter("feed", spread, unclear)[0] is None, "day and month can be swapped"
    assert infer_adapter('x"; DROP', OLD, OLD.replace(",A,", ",a,"))[0] is None, "names go into SQL only when plain"


# --- rehearsal: a fix that repairs the number but damages other rows is refused --------------------------------


class _Kit(ReplayKit):
    def __init__(self) -> None:  # two changes: the second one's undo repairs the metric and breaks good rows
        pass


def test_side_effects_are_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    from collections import Counter

    from alibi.remediate import rehearse
    from alibi.replay.sandbox import Snapshot

    broken = Snapshot(0.5, {"t": Counter({("a", 1): 1, ("b", 0): 1})}, [])
    healthy = Snapshot(1.0, {"t": Counter({("a", 1): 1, ("b", 1): 1})}, [])
    fixed = Snapshot(1.0, {"t": Counter({("a", 9): 1, ("b", 1): 1})}, [])
    kit = _Kit()
    kit.artifacts = [Artifact.__new__(Artifact)]
    kit.metric_sql = ""
    monkeypatch.setattr(_Kit, "artifacts_for", lambda self, sid: {0})
    monkeypatch.setattr(_Kit, "state", lambda self, use: None)
    runs = iter([broken, healthy, fixed])
    monkeypatch.setattr(rehearse, "run_snapshot", lambda *a: next(runs))
    result = Stage(kit, load_config(), 0.9, True).rehearse(["x"], [])
    assert result.status == "side_effects" and result.recovery == 1.0 and result.rows_made_worse == 1


def test_out_of_time_still_ends_with_a_recommendation(bundles: Path, tmp_path: Path) -> None:
    cfg = load_config()
    cfg = cfg.model_copy(update={"budget": cfg.budget.model_copy(update={"wall_clock_seconds": 0.0})})
    pkg = investigate(bundles / "running_example", tmp_path / "o", Options(config=cfg))
    assert pkg.recommendation.decision in ("investigate_more", "confirm_first", "make_change")
    assert pkg.recommendation.rehearsal.status == "not_possible"
