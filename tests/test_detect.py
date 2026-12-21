"""Stage 1: incidents vs false alarms vs not enough data; non-metric signals; alert grouping; severity."""

from __future__ import annotations


def test_seasonal_dip_is_a_false_alarm_with_full_report(run_once) -> None:
    pkg, out = run_once("t_seasonal")
    assert pkg.verdict == "false_alarm"
    assert "weekday" in pkg.verdict_reason
    assert pkg.verdict_evidence and pkg.evidence
    assert (out / "report.html").is_file()


def test_planned_maintenance_is_a_false_alarm(run_once) -> None:
    pkg, _ = run_once("t_maintenance")
    assert pkg.verdict == "false_alarm"
    assert "maintenance" in pkg.verdict_reason


def test_job_failure_signal_without_metric_history(run_once) -> None:
    pkg, _ = run_once("t_auth")
    assert pkg.incident["signal"]["kind"] == "job_failure"
    assert pkg.verdict == "incident"
    assert pkg.confidence["level"] == "SUPPORTED"


def test_alerts_grouped_by_lineage_and_time(run_once) -> None:
    pkg, _ = run_once("running_example")
    assert len(pkg.alerts["grouped"]) == 1 and len(pkg.alerts["unrelated"]) == 1


def test_severity_has_reason_and_blast_radius(run_once) -> None:
    pkg, _ = run_once("running_example")
    assert pkg.severity["level"] in ("SEV1", "SEV2", "SEV3")
    assert "downstream" in pkg.severity["reason"]
    assert pkg.blast_radius["count"] >= 2
