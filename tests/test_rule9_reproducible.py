"""Rule 9: pinned and recorded; repeat runs reach the same verdict."""

from __future__ import annotations

from pathlib import Path

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config


def test_repeat_runs_same_result(bundles: Path, tmp_path: Path) -> None:
    results = []
    for i in range(3):
        pkg = investigate(bundles / "running_example", tmp_path / f"o{i}", Options(config=load_config()))
        results.append(
            (
                pkg.verdict,
                pkg.root_cause.suspect_id if pkg.root_cause else None,
                pkg.confidence["level"],
                [s.id for s in pkg.suspects],
                [(r.suspect_id, r.undo_recovery) for r in pkg.replay.per_suspect],
            )
        )
    assert results[0] == results[1] == results[2]


def test_reproducibility_block_is_complete(run_once) -> None:
    pkg, _ = run_once("running_example")
    r = pkg.reproducibility
    for key in (
        "alibi_version",
        "config_digest",
        "replay_threshold",
        "seed",
        "prompt_hashes",
        "playbook_hashes",
        "llm",
        "python",
        "dependencies",
        "bundle_digest",
    ):
        assert r.get(key) not in (None, {}, ""), key
    assert set(r["prompt_hashes"]) >= {"hypotheses.v1", "diagnosis.v1", "tool_plan.v1"}


def test_dependencies_are_pinned() -> None:
    text = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
    deps = text.split("dependencies = [")[1].split("]")[0]
    assert all("==" in line for line in deps.splitlines() if line.strip().startswith('"'))
