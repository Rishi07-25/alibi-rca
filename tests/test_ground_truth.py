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
