"""Programmatic entry point: investigate one bundle and write the three outputs."""

from __future__ import annotations

from pathlib import Path

from alibi.agent import Options, Run
from alibi.gateway import SourceAdapter
from alibi.report.build import write_outputs
from alibi.report.package import Package


def investigate(source: Path | SourceAdapter, out_dir: Path, opts: Options) -> Package:
    run = Run(source, opts)
    run.execute()
    return write_outputs(run, Path(out_dir))
