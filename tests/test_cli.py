"""The command line itself: every command's help renders, and investigate runs on a bundle."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from alibi.cli import app

runner = CliRunner()


@pytest.mark.parametrize(
    "args", [["--help"], ["investigate", "--help"], ["generate", "--help"], ["evaluate", "--help"], ["demo", "--help"]]
)
def test_help_renders(args: list[str]) -> None:
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "Usage" in result.output


def test_investigate_command(bundles: Path, tmp_path: Path) -> None:
    result = runner.invoke(app, ["investigate", str(bundles / "running_example"), "--out", str(tmp_path), "--no-llm"])
    assert result.exit_code == 0, result.output
    assert "PROVEN" in result.output and (tmp_path / "report.html").is_file()
