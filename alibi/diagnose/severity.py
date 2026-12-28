"""Severity, from business impact, threshold breach, downstream spread, duration and data freshness (code only)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from alibi.detect.detector import FAILED, _direction_from_threshold
from alibi.investigate.lineage import norm
from alibi.timeutil import iso

if TYPE_CHECKING:
    from alibi.agent import Run
    from alibi.bundle.records import Signal
    from alibi.detect.detector import Detection

CRITICAL_TIERS = ("tier1", "tier-1", "tier 1", "t1", "critical", "p0", "p1", "high")


def business_impact(run: Run) -> list[dict[str, Any]]:
    """Catalog entries for the alerting component and everything downstream of it (what the business loses)."""
    bundle, det = run.bundle, run.det
    if bundle is None or not bundle.catalog:
        return []
    affected = {norm(c) for c in run.blast_radius()["components"]}  # type: ignore[union-attr]
    if det and det.signal_node:
        affected.add(norm(run.graph.display(det.signal_node)))
    if bundle.signal and bundle.signal.component:
        affected.add(norm(bundle.signal.component))
    out = []
    for e in bundle.catalog:
        if norm(e.component) in affected:
            critical = bool(e.tier and e.tier.strip().lower() in CRITICAL_TIERS)
            out.append(
                {
                    "component": e.component,
                    "tier": e.tier,
                    "customer_facing": e.customer_facing,
                    "sla": e.sla,
                    "impact": e.impact,
                    "critical": critical or bool(e.customer_facing),
                    "evidence_id": e.evidence_id,
                }
            )
    return out


def _describe_business(b: dict[str, Any]) -> str:
    facts = [b["tier"], "customer-facing" if b["customer_facing"] else None, f"SLA {b['sla']}" if b["sla"] else None]
    return f"{b['component']} ({', '.join(x for x in facts if x) or 'catalogued'})"


def assess_severity(run: Run) -> dict[str, Any]:
    """Severity from business impact, SLA/threshold breach and downstream spread. Every input is named in the reason."""
    det, bundle = run.det, run.bundle
    if det is None or det.verdict != "incident":
        return {
            "level": "SEV4",
            "reason": f"not an incident ({det.verdict if det else 'not analysed'})",
            "business_impact": [],
            "evidence_ids": [],
        }
    sig = bundle.signal if bundle else None
    radius = run.blast_radius()
    spread = int(radius["count"])  # type: ignore[call-overload]
    impact = abs(det.deviation) if det.deviation is not None else None
    breach = None
    if sig and sig.value is not None and sig.threshold is not None:
        direction = sig.direction or _unstated_direction(det, sig)
        breach = sig.value < sig.threshold if direction == "drop" else sig.value > sig.threshold
    business = business_impact(run)
    critical = [b for b in business if b["critical"]]
    parts = [
        f"relative deviation {impact:.0%}" if impact is not None else "deviation unknown",
        "SLA/threshold breached" if breach else ("threshold not breached" if breach is False else "no threshold given"),
        f"{spread} downstream component(s)",
    ]
    if business:
        parts.append("business impact: " + ", ".join(_describe_business(b) for b in business))
    elif bundle is not None and not bundle.catalog:
        parts.append("business impact unknown (no service catalog)")
    else:
        parts.append("no catalogued component affected")
    if sig and sig.kind == "job_failure":
        parts.append("job failure")
    duration = duration_hours(run)
    parts.append(f"disrupted for {duration:.1f} h before the signal" if duration is not None else "duration unknown (no onset)")
    fresh = _freshness(run)
    if fresh is not None:
        parts.append(f"data freshness: {fresh['text']}")
    if breach and (critical or (impact or 0) >= 0.3 or spread >= 3):
        level = "SEV1"
    elif breach or critical or (impact or 0) >= 0.15 or (sig and sig.kind == "job_failure" and spread >= 1):
        level = "SEV2"
    else:
        level = "SEV3"
    if level == "SEV3" and duration is not None and duration >= LONG_DISRUPTION_HOURS:
        level = "SEV2"
        parts.append(f"raised to SEV2: disruption longer than {LONG_DISRUPTION_HOURS:g} h")
    evidence = [
        e
        for e in [
            det.evidence[0] if det.evidence else None,
            *radius["evidence_ids"],  # type: ignore[misc]
            *[b["evidence_id"] for b in business],
            fresh["evidence_id"] if fresh else None,
        ]
        if e
    ]
    return {
        "level": level,
        "reason": "; ".join(parts),
        "business_impact": business,
        "duration_hours": round(duration, 2) if duration is not None else None,
        "data_freshness": fresh,
        "evidence_ids": evidence,
    }


def _unstated_direction(det: Detection, sig: Signal) -> str | None:
    """Which way the value moved. The usual value shows it best. Without one, the detector's reading of the
    threshold is used, which takes the alert to be a breach."""
    usual = (det.baseline or {}).get("median")
    if isinstance(usual, int | float) and sig.value != usual:
        return "rise" if sig.value > usual else "drop"  # type: ignore[operator]
    return _direction_from_threshold(sig, sig.value)  # type: ignore[arg-type]


LONG_DISRUPTION_HOURS = 6.0  # a disruption this long is at least SEV2 (FAQ Q46: duration of the disruption)


def duration_hours(run: Run) -> float | None:
    """Hours from the detected onset to the signal. None when either is unknown."""
    det, sig = run.det, run.bundle.signal if run.bundle else None
    if det is None or det.onset is None or sig is None or sig.observed_at is None:
        return None
    return max(0.0, (sig.observed_at - det.onset).total_seconds() / 3600)


def _freshness(run: Run) -> dict[str, Any] | None:
    """How stale the inputs of the alerting component were: of the jobs upstream of it, the one whose last
    successful run before the signal is oldest. None when there is no run history on that path."""
    bundle, det = run.bundle, run.det
    sig = bundle.signal if bundle else None
    if bundle is None or det is None or sig is None or sig.observed_at is None or not bundle.runs:
        return None
    node = det.signal_node
    if not node or node not in run.graph.names:
        return None
    upstream = {n for n, d in run.graph.upstream(node) if d > 0}
    latest: dict[str, Any] = {}
    for r in bundle.runs:
        job = run.graph.resolve(r.job) or norm(r.job)
        if job not in upstream or not r.ended_at or r.ended_at > sig.observed_at:
            continue
        if any(f in r.status.lower() for f in FAILED):
            continue
        if job not in latest or r.ended_at > latest[job].ended_at:
            latest[job] = r
    if not latest:
        return None
    stalest = min(latest.values(), key=lambda r: r.ended_at)
    age = (sig.observed_at - stalest.ended_at).total_seconds() / 3600
    return {
        "job": stalest.job,
        "last_success_utc": iso(stalest.ended_at),
        "age_hours": round(age, 2),
        "text": f"stalest upstream input {stalest.job} last refreshed {age:.1f} h before the signal",
        "evidence_id": stalest.evidence_id,
    }
