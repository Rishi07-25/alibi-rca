"""A plain-language description can be the signal: it says where to look, and the data decides."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from alibi.agent import Options
from alibi.api import investigate
from alibi.report.package import Package


def _run(bundles: Path, tmp_path: Path, name: str, text: str, opts: Options) -> Package:
    bundle = tmp_path / "bundle"
    shutil.copytree(bundles / name, bundle)
    (bundle / "signal.json").unlink()
    (bundle / "signal.txt").write_text(text)
    return investigate(bundle, tmp_path / "out", opts)


@pytest.mark.parametrize(
    "text",
    [
        "on_time_share for CHN dropped to 0.2431 at 2026-11-11T08:00:00+05:30. Please investigate.",
        "The on-time share has collapsed since this morning and the dashboard looks wrong.",
    ],
)
def test_description_reaches_the_same_answer_as_the_structured_signal(bundles, tmp_path, opts, run_once, text) -> None:
    structured, _ = run_once("running_example")
    pkg = _run(bundles, tmp_path, "running_example", text, opts)
    assert pkg.verdict == "incident"
    assert pkg.root_cause is not None and pkg.root_cause.suspect_id == structured.root_cause.suspect_id
    assert pkg.confidence["level"] == structured.confidence["level"]
    assert "derived:signal:resolved" in pkg.verdict_evidence


def test_value_comes_from_the_data_not_the_text(bundles, tmp_path, opts) -> None:
    text = "on_time_share for BLR dropped to 0.01 at 2026-11-11T08:00:00+05:30"
    pkg = _run(bundles, tmp_path, "running_example", text, opts)
    assert pkg.verdict == "false_alarm"
    assert "0.01 " not in pkg.verdict_reason


def test_unrecognised_description_is_not_dismissed_as_a_false_alarm(bundles, tmp_path, opts) -> None:
    pkg = _run(bundles, tmp_path, "running_example", "Something is broken, please help.", opts)
    assert pkg.verdict == "insufficient_data"
    assert pkg.root_cause is None


def test_description_of_a_failed_job(bundles, tmp_path, opts, run_once) -> None:
    structured, _ = run_once("t_auth")
    job = structured.incident["signal"]["component"]
    pkg = _run(bundles, tmp_path, "t_auth", f"The job {job} keeps failing.", opts)
    assert pkg.incident["signal"]["kind"] == "job_failure"
    assert pkg.root_cause is not None and pkg.root_cause.suspect_id == structured.root_cause.suspect_id
