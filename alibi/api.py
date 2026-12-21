"""Programmatic entry point: investigate one bundle and write the three outputs."""

from __future__ import annotations

from pathlib import Path

from alibi.agent import Options, Run
from alibi.report.build import write_outputs
from alibi.report.package import Package


def investigate(bundle_dir: Path, out_dir: Path, opts: Options) -> Package:
    run = Run(Path(bundle_dir), opts)
    run.execute()
    return write_outputs(run, Path(out_dir))
