"""Ground truth lives outside every bundle and the agent cannot reach it."""

from __future__ import annotations

from pathlib import Path

import pytest

from alibi.gateway import AccessDenied, LocalDirAdapter, ReadOnlyGateway


def test_truth_is_outside_bundles(bundles: Path, truth_dir: Path) -> None:
    for b in bundles.iterdir():
        files = [p.name for p in b.rglob("*")]
        assert not any("truth" in f.lower() for f in files)
        assert (truth_dir / f"{b.name}.json").is_file()
        assert truth_dir.resolve() not in b.resolve().parents


def test_agent_cannot_read_truth(bundles: Path) -> None:
    gw = ReadOnlyGateway(LocalDirAdapter(bundles / "running_example"))
    with pytest.raises(AccessDenied):
        gw.read_text("../../truth/running_example.json")


def test_truth_values_absent_from_bundle_text(bundles: Path, truth_dir: Path) -> None:
    import json

    truth = json.loads((truth_dir / "running_example.json").read_text())
    blob = "\n".join(p.read_text(errors="ignore") for p in (bundles / "running_example").rglob("*") if p.is_file())
    assert truth["fault_type"] not in blob
    assert "is_cause" not in blob and "red_herring" not in blob


def test_answer_key_v2_promotes_a_herring_that_moves_the_metric(tmp_path) -> None:
    import json

    from simulator.generate import Spec, generate

    generate([Spec("k", 9103, "config_grace", ("api_throttle", "after_onset"))], tmp_path)
    truth = json.loads((tmp_path / "truth" / "k.json").read_text())
    shares = truth["measured_shares"]
    promoted = [i for i, s in shares.items() if max(s.values()) >= 0.2]
    assert promoted and set(promoted) <= {c["id"] for c in truth["causes"]}
    assert any("answer key v2" in n for n in truth["notes"])


def test_first_heldout_set_still_reproduces_its_frozen_bytes(tmp_path) -> None:
    import shutil
    from pathlib import Path

    from simulator.sets import HELDOUT, verify_frozen, write_sets

    frozen = Path(__file__).parents[1] / "evaluation" / "data" / "heldout" / "FROZEN.json"
    (tmp_path / "heldout").mkdir()
    shutil.copy(frozen, tmp_path / "heldout" / "FROZEN.json")
    assert write_sets(tmp_path, "heldout") == {"heldout": len(HELDOUT)}
    assert verify_frozen(tmp_path / "heldout") == []
