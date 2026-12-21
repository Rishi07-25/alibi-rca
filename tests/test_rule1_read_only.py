"""Rule 1: read-only. One gateway with list/read/search only; bundle bytes unchanged; no escape from the bundle."""

from __future__ import annotations

import hashlib
import inspect
import os
import shutil
from pathlib import Path

import pytest

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config
from alibi.gateway import READ_ONLY_OPERATIONS, AccessDenied, LocalDirAdapter, ReadOnlyGateway
from alibi.investigate.tools import TOOLS


def _hashes(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def _mtimes(root: Path) -> dict[str, float]:
    return {str(p.relative_to(root)): p.stat().st_mtime for p in sorted(root.rglob("*"))}


def test_bundle_bytes_and_tree_unchanged_by_a_full_run(bundles: Path, tmp_path: Path) -> None:
    bundle = tmp_path / "b"
    shutil.copytree(bundles / "running_example", bundle)
    before, mtimes = _hashes(bundle), _mtimes(bundle)
    investigate(bundle, tmp_path / "out", Options(config=load_config()))
    assert _hashes(bundle) == before
    assert _mtimes(bundle) == mtimes


def test_gateway_public_surface_is_read_only() -> None:
    public = {n for n, _ in inspect.getmembers(ReadOnlyGateway, inspect.isfunction) if not n.startswith("_")}
    assert public == set(READ_ONLY_OPERATIONS)
    adapter_public = {n for n, _ in inspect.getmembers(LocalDirAdapter, inspect.isfunction) if not n.startswith("_")}
    assert adapter_public == {"list", "read_bytes"}


def test_llm_tools_are_read_only_and_frozen() -> None:
    assert set(TOOLS) == {"list_files", "read_file", "search", "query_metrics", "query_runs"}
    with pytest.raises(TypeError):
        TOOLS["write_file"] = lambda ctx: {}  # type: ignore[index]


def test_adapter_opens_files_read_only() -> None:
    src = inspect.getsource(LocalDirAdapter)
    assert '"rb"' in src and '"w' not in src and "'w" not in src and "unlink" not in src


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "logs/../../outside.txt", "C:\\windows", "a\x00b"])
def test_path_traversal_blocked(tmp_path: Path, path: str) -> None:
    (tmp_path / "bundle").mkdir()
    (tmp_path / "outside.txt").write_text("secret")
    gw = ReadOnlyGateway(LocalDirAdapter(tmp_path / "bundle"))
    with pytest.raises((AccessDenied, FileNotFoundError)):
        gw.read_text(path)


def test_symlink_leaving_the_bundle_is_refused(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (tmp_path / "outside.txt").write_text("password=hunter2")
    os.symlink(tmp_path / "outside.txt", bundle / "leak.log")
    os.symlink(tmp_path, bundle / "dirlink")
    (bundle / "inside.log").write_text("2026-01-01T00:00:00Z INFO ok\n")
    os.symlink(bundle / "inside.log", bundle / "alias.log")
    gw = ReadOnlyGateway(LocalDirAdapter(bundle))
    files = gw.list_files()
    assert "leak.log" not in files and not any(f.startswith("dirlink") for f in files)
    assert "alias.log" in files, "a link that stays inside the bundle is fine"
    assert any("leak.log" in r for r in gw.refused)
    with pytest.raises(AccessDenied):
        gw.read_text("leak.log")
