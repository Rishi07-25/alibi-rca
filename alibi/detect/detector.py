"""Stage 1: is this a real incident, a false alarm, or is there not enough data to say?

Statistics and rules only. No LLM.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from alibi.bundle.records import Bundle, LogLine, MetricPoint, RunRecord, Signal, unsettled
from alibi.config import DetectConfig
from alibi.detect.freetext import quoted_lines, resolve_free_text, resolve_metric_expression, resolve_named_metric
from alibi.detect.stats import SHORT_METHOD, Baseline, MetricIndex, SeriesKey, is_anomalous
from alibi.evidence import EvidenceStore
from alibi.investigate.lineage import Lineage, norm
from alibi.timeutil import iso, template

FAILED = ("fail", "error", "timeout", "timed_out", "killed", "skipped", "aborted", "cancel")


@dataclass
class Detection:
    verdict: str  # incident | false_alarm | insufficient_data
    reason: str
    evidence: list[str] = field(default_factory=list)
    onset: datetime | None = None
    symptom: str = ""
    series: SeriesKey | None = None
    baseline: dict[str, object] | None = None
    deviation: float | None = None
    grouped_alerts: list[str] = field(default_factory=list)
    unrelated_alerts: list[str] = field(default_factory=list)
    duplicate_alerts: list[str] = field(default_factory=list)  # same alert name and component as one seen before
    signal_node: str | None = None
    notes: list[str] = field(default_factory=list)


def detect(bundle: Bundle, index: MetricIndex, graph: Lineage, store: EvidenceStore, cfg: DetectConfig) -> Detection:
    sig = bundle.signal
    if sig is None:
        return Detection("insufficient_data", "no signal could be found in the bundle")
    if sig.free_text:
        sig = bundle.signal = resolve_free_text(sig, bundle, index, graph, store)
    elif sig.kind in ("other", "error_alert") and sig.metric is None:
        sig = bundle.signal = resolve_named_metric(sig, index, store)
    if sig.kind == "metric" and sig.metric and not index.find(sig.metric, sig.component, sig.segment):
        sig = bundle.signal = resolve_metric_expression(sig, index, store)
    node = _signal_node(sig, graph, bundle)
    if sig.kind == "metric" and not index.find(sig.metric, sig.component, sig.segment):
        job = _job_named_by(sig, bundle)
        if job is not None:  # an alert that counts failures of a job, without the history of that count
            store.derived(
                "signal:resolved", f"no history of {sig.metric}, so the runs of {job} are judged instead", [sig.evidence_id]
            )
            sig = bundle.signal = replace(sig, kind="job_failure", component=job)
            node = _signal_node(sig, graph, bundle)
    if sig.kind == "metric":
        det = _metric(sig, bundle, index, graph, store, cfg)
    elif sig.kind == "job_failure":
        det = _job_failure(sig, bundle, store)
    else:
        det = _error_alert(sig, bundle, graph, store)
    det.signal_node = node
    if det.verdict == "incident":
        _maintenance(det, sig, bundle, graph, node)
    _group_alerts(det, sig, bundle, graph, node, cfg)
    if store.exists("derived:signal:resolved"):
        det.evidence.insert(0, "derived:signal:resolved")
    if sig.evidence_id not in det.evidence:
        det.evidence.insert(0, sig.evidence_id)
    return det


def _job_named_by(sig: Signal, bundle: Bundle) -> str | None:
    """The job with a recent failure whose full name stands in the alert."""
    text = f"_{norm(f'{sig.component} {sig.name} {sig.message} {sig.segment}')}_"
    if sig.observed_at is None:
        return None
    since = sig.observed_at - timedelta(hours=48)
    broken = [r for r in bundle.runs if failed(r.status) and r.started_at and since <= r.started_at <= sig.observed_at]
    named = [r for r in broken if f"_{norm(r.job)}_" in text]
    return max(named, key=lambda r: (len(r.job), r.started_at)).job if named else None


def _signal_node(sig: Signal, graph: Lineage, bundle: Bundle) -> str | None:
    for cand in (sig.component, sig.metric, sig.name):
        n = graph.resolve(cand)
        if n:
            return n
    if sig.kind == "metric" and sig.metric:
        comp = next((m.component for m in bundle.metrics if norm(m.metric) == norm(sig.metric) and m.component), None)
        if comp:
            return graph.resolve(comp) or norm(comp)
    return norm(sig.component) or None


def _is_day_row(bundle: Bundle, point: MetricPoint | None) -> bool:
    if point is None:
        return True
    zone = bundle.time_styles.get(point.evidence_id.split("#", 1)[0], (None, False))[0] or UTC
    return any((t.hour, t.minute) == (0, 0) for t in (point.ts, point.ts.astimezone(zone)))


def _within_step(index: MetricIndex, key: SeriesKey, onset: datetime) -> datetime:
    """An hour that is a third as bad as the next one broke after two thirds of it. Only matters for coarse figures."""
    step = index.cadence(key)
    points = [p for p in index.series(key) if onset <= p.ts <= onset + step]
    usual = [index.baseline(key, p.ts) for p in points]
    if step < timedelta(minutes=15) or len(points) < 2 or usual[0] is None or usual[1] is None:
        return onset
    first, second = (abs(p.value - b.median) for p, b in zip(points[:2], usual[:2], strict=True))  # type: ignore[union-attr]
    return onset + step * (1 - first / second) if 0 < first < 0.9 * second else onset


def _metric(
    sig: Signal, bundle: Bundle, index: MetricIndex, graph: Lineage, store: EvidenceStore, cfg: DetectConfig
) -> Detection:
    keys = index.find(sig.metric, sig.component, sig.segment)
    if not keys or sig.observed_at is None:
        missing = "metric history" if not keys else "signal timestamp"
        return Detection(
            "insufficient_data",
            f"no {missing} to compare the signal against",
            symptom=_symptom(sig),
            notes=[f"missing: {missing}"],
        )
    if sig.metric is None and len(keys) > 1:  # picking one would compare the value with another measure's history
        reason = f"the signal does not name a metric and {len(keys)} series could be the one it means"
        bundle.problems.append(f"{sig.evidence_id}: {reason}")
        return Detection("insufficient_data", reason, symptom=_symptom(sig), notes=["missing: the metric name of the signal"])
    key = next((k for k in keys if norm(k.segment) == norm(sig.segment)), keys[0])
    value = sig.value
    point = index.latest(key, sig.observed_at)
    sparse = point is not None and index.is_sparse(key)
    old = point is not None and sig.observed_at - point.ts > timedelta(minutes=45)
    at = point.ts if point is not None and (sparse or old) else sig.observed_at
    if value is None and point is not None:
        value = point.value
    if value is None:
        return Detection("insufficient_data", "the signal carries no value and no matching data point", symptom=_symptom(sig))
    hour_bl = index.baseline(key, at)
    week_bl = index.baseline(key, at, weekday=True)
    if hour_bl is None:
        return Detection(
            "insufficient_data",
            f"fewer than {cfg.min_samples} comparable historical points for {key.label()}",
            symptom=_symptom(sig),
            series=key,
        )
    direction = sig.direction or _direction_from_threshold(sig, value)
    thr = cfg.robust_z_threshold
    z_hour = hour_bl.z(value)
    z_week = week_bl.z(value) if week_bl else None
    base_id = _baseline_evidence(store, key, at, hour_bl, week_bl, value)
    evidence = [sig.evidence_id, base_id] + ([point.evidence_id] if point else [])
    bl_info = _bl_dict(hour_bl, z_hour, week_bl, z_week)
    deviation = (value - hour_bl.median) / abs(hour_bl.median) if hour_bl.median else None
    span = timedelta(days=21) if sparse else timedelta(hours=24)
    finding = index.analyse(key, at - span, at, direction)
    while finding.onset and span < timedelta(days=21) and finding.onset - (at - span) <= index.cadence(key):
        span *= 2  # it was already abnormal when the window opened, so it began earlier
        finding = index.analyse(key, at - span, at, direction)
    onset = finding.onset or at
    if sparse:  # the row of a day is complete at the end of that day; a check at nine o'clock is true at nine o'clock
        onset = min(onset + (index.cadence(key) if _is_day_row(bundle, point) else timedelta(0)), sig.observed_at)
        told = [ln.ts for ln in quoted_lines(bundle) if ln.ts and onset < ln.ts <= sig.observed_at]
        onset = max(told, default=onset)  # the last log line with the very figure that was reported says when it came in
    elif graph.empty:
        onset = min(_within_step(index, key, onset), sig.observed_at)
    if is_anomalous(z_hour, direction, thr):
        marked = _marked_days(bundle, index, key, at, value, hour_bl) if sparse else None
        if marked is not None:
            return Detection("false_alarm", marked[0], [*evidence, *marked[1]], None, _symptom(sig), key, bl_info, deviation)
        if z_week is not None and not is_anomalous(z_week, direction, thr):
            return Detection(
                "false_alarm",
                f"value {value:.4g} is abnormal against the same hour on all days (z={z_hour:.1f}) but normal for the "
                f"same weekday and hour (median {week_bl.median:.4g}, z={z_week:.1f}): known weekly seasonality",
                evidence,
                None,
                _symptom(sig),
                key,
                bl_info,
                deviation,
            )
        return Detection(
            "incident",
            f"value {value:.4g} vs baseline median {hour_bl.median:.4g} ({hour_bl.method}, n={hour_bl.n}), robust z={z_hour:.1f}",
            evidence,
            onset,
            _symptom(sig),
            key,
            bl_info,
            deviation,
        )
    if hour_bl.method == SHORT_METHOD:  # enough to see a break, too little to call a value normal
        reason = f"fewer than {cfg.min_samples} comparable historical points for {key.label()}, and no clear break in the few there are"
        return Detection("insufficient_data", reason, evidence, symptom=_symptom(sig), series=key)
    return Detection(
        "false_alarm",
        f"value {value:.4g} is within normal variation of {hour_bl.method} (median {hour_bl.median:.4g}, z={z_hour:.1f}, "
        f"threshold {thr})",
        evidence,
        None,
        _symptom(sig),
        key,
        bl_info,
        deviation,
    )


def _marked_days(
    bundle: Bundle, index: MetricIndex, key: SeriesKey, at: datetime, value: float, usual: Baseline
) -> tuple[str, list[str]] | None:
    """A day that a calendar marks is normal when the earlier days with the same mark had the same unusual level."""
    points = {p.ts.date(): p for p in index.series(key)}
    for entry in bundle.calendar:
        if not entry.start <= at < entry.end:
            continue
        same = [e for e in bundle.calendar if e.title == entry.title and e.start < entry.start]
        earlier = [points[e.start.date()] for e in same if e.start.date() in points]
        # Closer to the earlier marked days than a quarter of the distance to a usual day.
        close = [p for p in earlier if abs(p.value - value) <= 0.25 * abs(usual.median - value)]
        if len(close) >= 2 and len(close) == len(earlier):
            days = ", ".join(str(p.ts.date()) for p in close)
            text = f"value {value:.4g} is far from a usual day (median {usual.median:.4g}), but the calendar marks this day "
            text += f"'{entry.title}', and the figure had the same level on every earlier day with that mark ({days})"
            return text, [entry.evidence_id, *(p.evidence_id for p in close[-3:])]
    return None


def _direction_from_threshold(sig: Signal, value: float) -> str | None:
    if sig.threshold is None:
        return None
    return "drop" if value < sig.threshold else "rise"


def _baseline_evidence(
    store: EvidenceStore, key: SeriesKey, ts: datetime, hour_bl: Baseline, week_bl: Baseline | None, value: float
) -> str:
    text = (
        f"baseline for {key.label()} at {iso(ts)}: {hour_bl.method} median={hour_bl.median:.4g} "
        f"scale={hour_bl.scale:.3g} n={hour_bl.n}; observed={value:.4g}"
    )
    if week_bl:
        text += f"; same weekday median={week_bl.median:.4g} n={week_bl.n}"
    return store.derived(f"baseline:{key.label()}", text, list(hour_bl.sample_ids))


def _bl_dict(hour_bl: Baseline, z_hour: float, week_bl: Baseline | None, z_week: float | None) -> dict[str, object]:
    d: dict[str, object] = {
        "method": hour_bl.method,
        "n": hour_bl.n,
        "median": round(hour_bl.median, 6),
        "scale": round(hour_bl.scale, 6),
        "robust_z": round(z_hour, 2),
    }
    if week_bl is not None and z_week is not None:
        d["weekday"] = {"n": week_bl.n, "median": round(week_bl.median, 6), "robust_z": round(z_week, 2)}
    return d


def _runs_for(job: str | None, bundle: Bundle) -> list[RunRecord]:
    if not job:
        return []
    n = norm(job)
    return sorted((r for r in bundle.runs if norm(r.job) == n), key=lambda r: r.started_at or datetime.min.replace(tzinfo=UTC))


def failed(status: str) -> bool:
    return any(w in status.lower() for w in FAILED)


def _job_failure(sig: Signal, bundle: Bundle, store: EvidenceStore) -> Detection:
    job = sig.component or sig.name
    runs = [r for r in _runs_for(job, bundle) if r.started_at]
    if not runs or sig.observed_at is None:
        return Detection(
            "incident",
            "job failure reported; no run history available to judge whether it is transient",
            symptom=_symptom(sig),
            notes=["missing: run history for the failed job"],
        )
    before = [r for r in runs if r.started_at <= sig.observed_at]
    after = [r for r in runs if r.started_at > sig.observed_at]
    history = [r for r in before if r.started_at < sig.observed_at - timedelta(hours=24)]
    finished = [r for r in history if not unsettled(r.status)]  # a running or unknown run is not a success
    failures = sum(failed(r.status) for r in finished)
    hist_fail = failures / len(finished) if finished else 0.0
    # A job is only dismissed as flaky if it would still count as flaky had every unfinished run worked.
    flaky = bool(history) and failures / len(history) >= 0.1
    recent = [r for r in before[-6:] if not unsettled(r.status)]
    recent_fail = [r for r in recent if failed(r.status)]
    onset = _first_of_last_failure_run(before)
    if onset is None:  # the runs show no failure, so the job's own new errors say when it began
        errors = [ln for ln in bundle.logs if ln.ts and ln.level in ("ERROR", "CRITICAL") and norm(ln.component) == norm(job)]
        unseen = _unseen_errors(errors, sig.observed_at)
        if unseen:
            eid = store.derived(
                f"errors:new:{norm(job)}",
                f"{len(unseen)} new error line(s) in {job}, the first at {iso(unseen[0].ts)}: {unseen[0].message[:160]}",
                [e.evidence_id for e in unseen[:3]],
            )
            reason = f"{job} was reported as failed and has logged {len(unseen)} error(s) of a new kind since {iso(unseen[0].ts)}"
            return Detection("incident", reason, [eid], unseen[0].ts, _symptom(sig))
    onset = onset or sig.observed_at
    evidence = [r.evidence_id for r in recent_fail[-3:]]
    fid = store.derived(
        f"runs:{norm(job)}",
        f"{job}: {len(recent_fail)} of last {len(recent)} finished runs failed; "
        f"historical failure rate {hist_fail:.0%} over {len(finished)} finished runs",
        evidence,
    )
    pending = bool(after) and unsettled(after[0].status)
    if after and not pending and not failed(after[0].status) and flaky and len(recent_fail) <= 1:
        return Detection(
            "false_alarm",
            f"isolated failure of a job that fails {hist_fail:.0%} of the time and succeeded on the next run",
            [fid, after[0].evidence_id],
            None,
            _symptom(sig),
        )
    return Detection(
        "incident",
        f"{len(recent_fail)} of the last {len(recent)} finished runs of {job} failed (historical failure rate {hist_fail:.0%})",
        [fid, *evidence],
        onset,
        _symptom(sig),
        notes=["missing: the outcome of the run that followed the failure"] if pending else [],
    )


def _first_of_last_failure_run(runs: list[RunRecord]) -> datetime | None:
    first = None
    for r in reversed(runs):
        if unsettled(r.status):  # neither ends a run of failures nor adds to it
            continue
        if failed(r.status):
            first = r.started_at
        else:
            break
    return first


def _error_alert(sig: Signal, bundle: Bundle, graph: Lineage, store: EvidenceStore) -> Detection:
    if sig.free_text and sig.component is None:
        return Detection(
            "insufficient_data",
            "the description names no metric, component or job found in the bundle, so it cannot be confirmed or dismissed",
            symptom=_symptom(sig),
            notes=["missing: a metric, component or job name in the description"],
        )
    if sig.observed_at is None:
        return Detection("insufficient_data", "alert has no usable timestamp", symptom=_symptom(sig))
    comp = norm(sig.component)
    all_errors = [ln for ln in bundle.logs if ln.ts and ln.level in ("ERROR", "CRITICAL")]
    errors = [ln for ln in all_errors if not comp or norm(ln.component) == comp]
    feeds = {n for n, _ in graph.upstream(graph.resolve(sig.component) or "")}
    unreadable = [
        ln
        for ln in bundle.logs
        if not ln.ts
        and ln.level in ("ERROR", "CRITICAL")
        and (not comp or norm(ln.component) == comp or graph.resolve(ln.component) in feeds)
    ]
    if not errors:  # the alert may be on a table while the errors are in the job that builds it
        errors = [ln for ln in all_errors if graph.resolve(ln.component) in feeds] if feeds else []
    if not errors and unreadable:
        return _times_unreadable(sig, unreadable)
    if not errors:
        return Detection(
            "incident",
            "alert fired; no error logs were provided to confirm or dismiss it",
            symptom=_symptom(sig),
            onset=sig.observed_at,
            notes=["missing: error logs for the alerting component"],
        )
    window = [e for e in errors if sig.observed_at - timedelta(hours=1) <= e.ts <= sig.observed_at]
    hist = [e for e in errors if sig.observed_at - timedelta(days=7) <= e.ts < sig.observed_at - timedelta(hours=2)]
    span_h = max(1.0, min(7 * 24.0, (sig.observed_at - min(e.ts for e in errors)).total_seconds() / 3600 - 2))
    rate = len(hist) / span_h
    ev = store.derived(
        f"errors:{comp or 'all'}",
        f"{len(window)} error lines in the hour before the alert; baseline {rate:.2f} per hour",
        [e.evidence_id for e in window[:3]],
    )
    if len(window) <= max(2, 3 * rate):
        open_run = _open_failure(sig, bundle, graph)
        if open_run is not None:
            since = store.derived(
                f"runs:open:{norm(open_run.job)}",
                f"{open_run.job} failed at {iso(open_run.started_at)} and has not succeeded since: {open_run.error[:160]}",
                [open_run.evidence_id],
            )
            return Detection(
                "incident",
                f"{open_run.job}, which feeds the alerting component, has failed since {iso(open_run.started_at)} without a success",
                [since],
                open_run.started_at,
                _symptom(sig),
            )
        unseen = _unseen_errors(errors, sig.observed_at)
        if unseen and _too_little_history(bundle, sig.observed_at):
            first = unseen[0]
            new = store.derived(
                f"errors:new:{comp or 'all'}",
                f"{len(unseen)} error line(s) of a kind not logged before, the first at {iso(first.ts)}: {first.message[:160]}",
                [e.evidence_id for e in unseen[:3]],
            )
            return Detection(
                "incident",
                f"{len(unseen)} error line(s) of a kind not seen before; the logs start too late to call this rate usual",
                [new],
                first.ts,
                _symptom(sig),
                notes=["missing: enough log history to know the usual error rate"],
            )
        if len(window) + len(unreadable) > max(2, 3 * rate):  # had their times been read, the answer could differ
            return _times_unreadable(sig, unreadable)
        return Detection(
            "false_alarm", f"error volume ({len(window)}/h) is not above the usual rate ({rate:.1f}/h)", [ev], None, _symptom(sig)
        )
    return Detection("incident", f"error volume {len(window)}/h vs usual {rate:.1f}/h", [ev], window[0].ts, _symptom(sig))


def _times_unreadable(sig: Signal, lines: list[LogLine]) -> Detection:
    return Detection(
        "insufficient_data",
        f"the times of {len(lines)} error line(s) could not be read, so the error volume before the alert is not known",
        [ln.evidence_id for ln in lines[:3]],
        symptom=_symptom(sig),
        notes=[f"missing: readable times for {len(lines)} error line(s)"],
    )


NORMAL_STRETCH = timedelta(days=2)


def _too_little_history(bundle: Bundle, observed: datetime) -> bool:
    """A low error rate only means "usual" when the logs also cover a normal stretch before the alert."""
    first = min((ln.ts for ln in bundle.logs if ln.ts), default=observed)
    return observed - first < NORMAL_STRETCH


def _open_failure(sig: Signal, bundle: Bundle, graph: Lineage) -> RunRecord | None:
    """The first failure of a job at or upstream of the alert that worked before and has not worked since."""
    node = graph.resolve(sig.component)
    feeds = {n for n, _ in graph.upstream(node)} if node else set()
    by_job: dict[str, list[RunRecord]] = {}
    for r in bundle.runs:
        if (
            r.started_at
            and r.started_at <= sig.observed_at
            and (graph.resolve(r.job) in feeds or norm(r.job) == norm(sig.component))
        ):
            by_job.setdefault(norm(r.job), []).append(r)
    found = []
    for runs in by_job.values():
        runs.sort(key=lambda r: r.started_at)
        streak = [r for r in runs if r.started_at >= (_first_of_last_failure_run(runs) or datetime.max.replace(tzinfo=UTC))]
        if streak and len(streak) < len(runs):
            found.append(streak[0])
    return min(found, key=lambda r: r.started_at, default=None)


def _unseen_errors(errors: list[LogLine], observed: datetime) -> list[LogLine]:
    """Errors in the last day whose wording never appeared earlier, oldest first."""
    start = observed - timedelta(hours=24)
    old = {template(e.message) for e in errors if e.ts < start}
    return sorted((e for e in errors if start <= e.ts <= observed and template(e.message) not in old), key=lambda e: e.ts)


def _maintenance(det: Detection, sig: Signal, bundle: Bundle, graph: Lineage, node: str | None) -> None:
    if not bundle.maintenance or sig.observed_at is None:
        return
    up = {n for n, _ in graph.upstream(node)} if node else set()
    for m in bundle.maintenance:
        covered = {graph.resolve(c) or norm(c) for c in m.components}
        if m.start <= sig.observed_at <= m.end and (not m.components or covered & (up | {node})):
            det.verdict = "false_alarm"
            det.reason = (
                f"the signal falls inside planned maintenance ({iso(m.start)} to {iso(m.end)}) on "
                f"{', '.join(m.components) or 'the platform'}: {m.reason}. Underlying deviation: {det.reason}"
            )
            det.evidence.append(m.evidence_id)
            return


def _group_alerts(det: Detection, sig: Signal, bundle: Bundle, graph: Lineage, node: str | None, cfg: DetectConfig) -> None:
    related = ({n for n, _ in graph.upstream(node)} | {n for n, _ in graph.downstream(node)}) if node else set()
    seen = {_alert_key(sig.name, sig.component, graph)}
    for a in sorted(bundle.alerts, key=lambda x: (x.fired_at is None, x.fired_at or datetime.min)):
        if a.evidence_id == sig.evidence_id:
            continue
        key = _alert_key(a.name, a.component, graph)
        if key is not None and key in seen:
            # A repeat notification of an alert already counted: kept as evidence, not as a new symptom.
            det.duplicate_alerts.append(a.evidence_id)
            continue
        seen.add(key)
        near = (
            a.fired_at
            and sig.observed_at
            and abs((a.fired_at - sig.observed_at).total_seconds()) <= cfg.group_window_minutes * 60
        )
        an = graph.resolve(a.component)
        if near and an and an in related:
            det.grouped_alerts.append(a.evidence_id)
        else:
            det.unrelated_alerts.append(a.evidence_id)


def _alert_key(name: str | None, component: str | None, graph: Lineage) -> tuple[str, str] | None:
    if not (name or "").strip():
        return None
    comp = (graph.resolve(component) or norm(component)) if component else ""
    return (" ".join((name or "").lower().split()), comp)


def _symptom(sig: Signal) -> str:
    if sig.kind == "metric":
        seg = f" for {sig.segment}" if sig.segment else ""
        val = f" = {sig.value:.4g}" if sig.value is not None else ""
        thr = f" (threshold {sig.threshold:g})" if sig.threshold is not None else ""
        return f"{sig.metric or 'unnamed metric'}{seg}{val}{thr} at {sig.observed_at_raw}"
    if sig.kind == "job_failure":
        return f"job {sig.component or sig.name} failed at {sig.observed_at_raw}: {sig.message}"[:300]
    return f"{sig.name}: {sig.message}"[:300]
