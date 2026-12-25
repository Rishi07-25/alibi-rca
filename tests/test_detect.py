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


def test_a_usual_quiet_weekday_is_not_the_start_of_a_fault() -> None:
    """A Sunday that is always lower, followed by a real fault: the fault starts at the fault, not on Sunday morning."""
    from datetime import UTC, datetime, timedelta

    from alibi.bundle.records import MetricPoint
    from alibi.config import load_config
    from alibi.detect.stats import MetricIndex, SeriesKey

    end = datetime(2026, 11, 29, 12, tzinfo=UTC)  # a Sunday
    points = []
    for h in range(24 * 35, -1, -1):
        ts = end - timedelta(hours=h)
        value = (90.0 if ts.weekday() == 6 else 100.0) + (h % 5) * 0.2
        points.append(
            MetricPoint(ts=ts, metric="rows", component="t", segment=None, value=0.0 if h < 3 else value, evidence_id=f"m#{h}")
        )
    index = MetricIndex(points, load_config().detect)
    found = index.analyse(SeriesKey("rows", "t", None), end - timedelta(hours=12), end, None)
    assert found.anomalous and found.onset == end - timedelta(hours=2)
