"""Suspects and the code-computed evidence for and against each one.

A suspect is anything that changed before the symptom: a change record, an external event, a new error
burst, a shift in a component's output data, or a run of job failures. Each suspect gets the same checks:

* timing        did it happen before the symptom's onset, inside the lookback window?
* lineage       is its component upstream of the symptom?
* output        did its own component's output become abnormal after it, and not before?
* control       for a change with a declared scope, did peers outside the scope stay healthy?
* runs          did jobs on its component start failing after it?
* model         only when nothing else named a cause: did a model link its line of evidence to the failure?
* effect        without lineage: can the SQL of this change do what the figure did?
* wording       without a control group: do the new errors name exactly what this change altered?

The number of error lines attached to a suspect is recorded as ``loudness`` and deliberately not scored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from alibi.bundle.records import Bundle, LogLine, unsettled
from alibi.config import AlibiConfig
from alibi.detect.detector import Detection, failed
from alibi.detect.freetext import quoted_lines
from alibi.detect.stats import ONSET_SHARE, Finding, MetricIndex
from alibi.evidence import EvidenceStore
from alibi.investigate import links
from alibi.investigate.lineage import Lineage, norm
from alibi.timeutil import iso, template

WEIGHTS = {
    "timing": (1.0, -4.0),
    "lineage": (2.0, -3.0),
    "output": (2.0, -2.0),
    "control": (3.0, -3.0),
    "runs": (1.0, 0.0),
    "wording": (2.0, 0.0),
    "model": (2.0, 0.0),
    "effect": (1.0, 0.0),
}
NO_LINEAGE = "no lineage provided"
UNMAPPED = (NO_LINEAGE, "the symptom's component is not in the lineage")
EXPLAINED_PENALTY = 3.0
SYMPTOM_SOURCES = ("error_burst", "run_failures")  # suspects that are the failure's own errors
DERIVED_PENALTY = 1.0  # suspects inferred from symptoms are less specific than recorded changes


@dataclass
class Check:
    result: str  # for | against | neutral | unknown
    detail: str
    evidence: list[str] = field(default_factory=list)
    about: str | None = None  # the component whose errors this check read
    coincidence: bool = False  # it only says that two things happened close together
    decisive: bool = False  # strong enough to count as a before-and-after comparison


@dataclass
class Suspect:
    id: str
    kind: str
    source: str  # change | event | error_burst | data_shift | run_failures | log_event | model_lead
    component: str | None
    node: str | None
    ts: datetime | None
    ts_raw: str | None
    summary: str
    evidence: list[str]
    scope: list[str] = field(default_factory=list)
    loudness: int = 0
    checks: dict[str, Check] = field(default_factory=dict)
    score: float = 0.0
    playbook: str | None = None
    status: str = "open"
    reason: str = ""
    extra_evidence: list[str] = field(default_factory=list)

    def all_evidence(self) -> list[str]:
        ids = list(self.evidence) + list(self.extra_evidence)
        for c in self.checks.values():
            ids += c.evidence
        return list(dict.fromkeys(ids))

    def against(self) -> list[str]:
        return [k for k, c in self.checks.items() if c.result == "against"]

    def supports(self) -> list[str]:
        return [k for k, c in self.checks.items() if c.result == "for"]


def extract_suspects(
    bundle: Bundle, det: Detection, graph: Lineage, index: MetricIndex, store: EvidenceStore, cfg: AlibiConfig
) -> list[Suspect]:
    observed = bundle.signal.observed_at if bundle.signal else None
    anchor = det.onset or observed
    if anchor is None:
        return []
    lo = anchor - timedelta(hours=cfg.investigate.lookback_hours)
    hi = observed or anchor
    suspects: list[Suspect] = []
    for c in bundle.changes:
        if c.ts is None or lo <= c.ts <= hi:
            ev = [c.evidence_id] + ([c.diff_evidence_id] if c.diff_evidence_id and "#" in c.diff_evidence_id else [])
            suspects.append(
                Suspect(
                    c.id,
                    c.kind,
                    "change",
                    c.component,
                    graph.resolve(c.component) or _node_from_files(graph, c.files),
                    c.ts,
                    c.ts_raw,
                    c.summary,
                    ev,
                    list(c.scope),
                )
            )
    for e in bundle.events:
        if e.ts is None or lo <= e.ts <= hi:
            comp = e.component or e.service
            suspects.append(
                Suspect(
                    e.id,
                    "external",
                    "event",
                    comp,
                    graph.resolve(e.component) or graph.resolve(e.service),
                    e.ts,
                    e.ts_raw,
                    f"{e.service}: {e.summary}",
                    [e.evidence_id],
                    list(e.scope),
                )
            )
    _attach_or_add_bursts(bundle, suspects, graph, lo, hi, cfg)
    _add_data_shifts(det, suspects, graph, index, store, lo, hi)
    _add_run_failures(bundle, suspects, graph, lo, hi)
    if not any(s.source in ("change", "event") for s in suspects):
        _add_log_events(bundle, det, suspects, graph, anchor, lo)
    return suspects


def _add_log_events(
    bundle: Bundle, det: Detection, suspects: list[Suspect], graph: Lineage, onset: datetime, lo: datetime
) -> None:
    """With no recorded change, a warning that is new, comes before the symptom and sits upstream of it is a lead."""
    feeds = {n for n, _ in graph.upstream(det.signal_node)} if det.signal_node else set()
    old = {template(ln.message) for ln in bundle.logs if ln.ts and ln.ts < lo}
    groups: dict[tuple[str, str], list[LogLine]] = {}
    for ln in bundle.logs:
        node = graph.resolve(ln.component)
        near = node in feeds or (not feeds and norm(ln.component) == det.signal_node)
        if ln.level == "WARN" and ln.ts and lo <= ln.ts <= onset and near and template(ln.message) not in old:
            groups.setdefault((norm(ln.component), template(ln.message)), []).append(ln)
    for (comp, _), lines in groups.items():
        first = lines[0]
        same = [ln for ln in bundle.logs if ln.ts and norm(ln.component) == comp]
        around = [ln for ln in same if abs((ln.ts - first.ts).total_seconds()) <= 1800]
        repeats = _repeats(around)
        text = f"{first.message[:200]}" + (
            f" (the same line was then logged twice: {repeats[0].message[:120]})" if repeats else ""
        )
        suspects.append(
            Suspect(
                f"log:{comp}:{len([s for s in suspects if s.source == 'log_event']) + 1}",
                "data" if repeats else "log",
                "log_event",
                first.component,
                graph.resolve(first.component),
                first.ts,
                first.ts_raw,
                text,
                list(dict.fromkeys([first.evidence_id, *(ln.evidence_id for ln in repeats)])),
            )
        )


def _repeats(lines: list[LogLine]) -> list[LogLine]:
    """The first message with identifying numbers that was logged twice word for word: the same work done again."""
    seen: dict[str, LogLine] = {}
    for ln in lines:
        if ln.level == "INFO" and sum(ch.isdigit() for ch in ln.message) >= 4:
            if ln.message in seen:
                return [seen[ln.message], ln]
            seen[ln.message] = ln
    return []


def _node_from_files(graph: Lineage, files: list[str]) -> str | None:
    for f in files:
        for part in re.split(r"[/.]", f):
            n = graph.resolve(part)
            if n:
                return n
    return None


def _attach_or_add_bursts(
    bundle: Bundle, suspects: list[Suspect], graph: Lineage, lo: datetime, hi: datetime, cfg: AlibiConfig
) -> None:
    """Group new ERROR/CRITICAL lines by component and template. A burst near a suspect on the same node is
    attached to it as evidence; otherwise it becomes its own suspect. Templates already common before the
    window are not new and are ignored."""
    groups: dict[tuple[str, str], list] = {}
    for ln in bundle.logs:
        if ln.ts is None or ln.level not in ("ERROR", "CRITICAL"):
            continue
        groups.setdefault((norm(ln.component), template(ln.message)), []).append(ln)
    merge = timedelta(minutes=cfg.investigate.burst_merge_minutes)
    for (comp, _), lines in sorted(_one_per_failure(groups).items(), key=lambda kv: kv[1][0].ts):
        inside = [ln for ln in lines if lo <= ln.ts <= hi]
        before = [ln for ln in lines if ln.ts < lo]
        if len(inside) < 3 or len(before) >= len(inside):
            continue
        first = inside[0]
        node = graph.resolve(first.component)
        host = next(
            (
                s
                for s in suspects
                if s.source in ("change", "event")
                and s.ts
                and abs(s.ts - first.ts) <= merge
                and (s.node == node or norm(s.component) == comp)
            ),
            None,
        )
        ids = [first.evidence_id, inside[len(inside) // 2].evidence_id, inside[-1].evidence_id]
        if host:
            host.loudness += len(inside)
            host.extra_evidence += [i for i in ids if i not in host.extra_evidence]
            continue
        sid = f"burst:{comp or 'logs'}:{len([s for s in suspects if s.source == 'error_burst']) + 1}"
        suspects.append(
            Suspect(
                sid,
                "error_burst",
                "error_burst",
                first.component,
                node,
                first.ts,
                first.ts_raw,
                f"{len(inside)} new error lines: {first.message[:160]}",
                list(dict.fromkeys(ids)),
                loudness=len(inside),
            )
        )


_OUTCOME = re.compile(
    r"(?i)^(marking task as failed|task failed|job failed|failed|error|aborting|giving up|exiting|traceback|retrying)\b"
    r"(?!.*:\s*\S+.*\w)"
)


def _one_per_failure(groups: dict[tuple[str, str], list[LogLine]]) -> dict[tuple[str, str], list[LogLine]]:
    """One failed attempt often logs several lines. Lines that only say it failed give way to the one that says why."""
    out = dict(groups)
    for key, lines in groups.items():
        if not _OUTCOME.search(lines[0].message):
            continue
        for other, theirs in groups.items():
            together = other[0] == key[0] and abs((theirs[0].ts - lines[0].ts).total_seconds()) <= 120
            if together and len(theirs) >= len(lines) and not _OUTCOME.search(theirs[0].message):
                out.pop(key, None)
    return out


def _add_data_shifts(
    det: Detection, suspects: list[Suspect], graph: Lineage, index: MetricIndex, store: EvidenceStore, lo: datetime, hi: datetime
) -> None:
    """Where the anomaly first appears on the path to the symptom, the source data may have shifted.

    A node qualifies if one of its series is abnormal now and none of its upstream nodes' series is.
    """
    if not det.signal_node or det.series is None:
        return
    upstream = [n for n, d in graph.upstream(det.signal_node) if d > 0]
    abnormal: dict[str, list] = {}
    for node in upstream:
        for key in _series_for(index, graph, node, det.series.segment):
            f = index.analyse(key, max(lo, hi - timedelta(hours=24)), hi, None)
            if f.anomalous and f.onset:
                abnormal.setdefault(node, []).append(f)
    for node, findings in abnormal.items():
        if any(u in abnormal for u, d in graph.upstream(node) if d > 0):
            continue
        f = min(findings, key=lambda x: x.onset)
        text = "; ".join(f"{x.key.label()} abnormal since {iso(x.onset)} (peak z {x.peak_z})" for x in findings)
        eid = store.derived(
            f"shift:{node}", f"output of {graph.display(node)} changed: {text}", [i for x in findings for i in x.evidence_ids]
        )
        suspects.append(
            Suspect(
                f"data:{node}",
                "data",
                "data_shift",
                graph.display(node),
                node,
                f.onset,
                iso(f.onset),
                f"output data of {graph.display(node)} shifted: {text}",
                [eid],
            )
        )


def _add_run_failures(bundle: Bundle, suspects: list[Suspect], graph: Lineage, lo: datetime, hi: datetime) -> None:
    by_job: dict[str, list] = {}
    for r in bundle.runs:
        if r.started_at and lo <= r.started_at <= hi and failed(r.status):
            by_job.setdefault(r.job, []).append(r)
    for job, runs in sorted(by_job.items()):
        node = graph.resolve(job)
        if len(runs) < 2 or any(s.node == node and s.source in ("change", "event") for s in suspects if node):
            continue
        if any(s.source == "error_burst" and norm(s.component) == norm(job) for s in suspects):  # the burst says why
            continue
        runs.sort(key=lambda r: r.started_at)
        suspects.append(
            Suspect(
                f"runs:{norm(job)}",
                "run_failure",
                "run_failures",
                job,
                node,
                runs[0].started_at,
                iso(runs[0].started_at),
                f"{len(runs)} failed runs of {job}: {runs[0].error[:160]}",
                [r.evidence_id for r in runs[:3]],
                [r.segment] if runs[0].segment else [],
            )
        )


def _series_for(index: MetricIndex, graph: Lineage, node: str, segment: str | None) -> list:
    keys = [k for k in index.series_keys() if graph.resolve(k.component) == node]
    if segment:
        seg = [k for k in keys if k.segment is None or norm(k.segment) == norm(segment)]
        return seg
    return keys


# ---------------------------------------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------------------------------------


def run_checks(s: Suspect, bundle: Bundle, det: Detection, graph: Lineage, index: MetricIndex, cfg: AlibiConfig) -> None:
    onset = det.onset or (bundle.signal.observed_at if bundle.signal else None)
    observed = bundle.signal.observed_at if bundle.signal else onset
    s.checks["timing"] = _timing(s, onset, cfg)
    s.checks["lineage"] = _lineage(s, det, graph)
    s.checks["output"] = _output(s, det, graph, index, observed)
    s.checks["control"] = _control(s, bundle, det, index, observed)
    s.checks["runs"] = _runs(s, bundle, graph, observed)
    if s.source in ("change", "event") and s.checks["lineage"].detail in UNMAPPED:
        _without_lineage(s, bundle, det, index, observed)
    if graph.empty or not bundle.metrics or s.checks["control"].result == "unknown":  # nothing stronger, so read the errors
        s.checks["wording"] = _wording(s, bundle, det, graph, observed)
    s.score = score(s)


def _without_lineage(s: Suspect, bundle: Bundle, det: Detection, index: MetricIndex, observed: datetime | None) -> None:
    """Nobody said what feeds what, so use names, the figures of runs, and the SQL itself."""
    change = next((c for c in bundle.changes if c.id == s.id), None)
    names = links.change_names(s.component, change)
    pair = links.shared_name(names, links.symptom_names(bundle, det)) if s.checks["lineage"].result == "unknown" else None
    if pair:
        s.checks["lineage"] = Check("for", f"no lineage was given, but {pair[0]} and {pair[1]} share their name", s.evidence[:1])
    if s.ts is None or observed is None or s.checks["timing"].result != "for":
        return
    if s.checks["lineage"].result == "unknown" and det.series:
        part = (det.series.segment, 1.0, "") if det.series.segment else links.main_part(index, det.series, observed)
        hit = links.names_part(f"{s.summary} {s.component or ''}", part[0]) if part else None
        if part and hit:
            detail = f"no lineage was given, but it names {hit}, where {part[1]:.0%} of the move is"
            s.checks["lineage"] = Check("for", detail, [*s.evidence[:1], *([part[2]] if part[2] else [])])
    z = float(str((det.baseline or {}).get("robust_z") or 0.0)) if det.series else 0.0
    direction = "drop" if z < 0 else "rise" if z > 0 else None
    effect = links.sql_effect(change.diff, direction) if change else None
    effect = effect or links.clock_effect(s.summary, _hours_moved(det))
    moved = links.moved_after(bundle, index, names, s.summary, s.ts, observed)
    if moved:
        label, onset, ids, last, first = moved
        text = f"{label} left its usual range at the first run after this change ({last.value:g}, then {first.value:g} at {iso(onset)})"
        s.checks["output"] = Check("for", text, [last.evidence_id, *ids])
    elif s.checks["output"].result in ("unknown", "neutral") and det.series and det.onset:
        lag = (det.onset - s.ts).total_seconds() / 3600
        steps = lag / max(index.cadence(det.series).total_seconds() / 3600, 1 / 60)
        sparse, label = index.is_sparse(det.series), det.series.label()
        # A daily figure that turned the day after may owe that to anything of two days, so it needs a second reason.
        if lag >= -0.25 and steps <= (1 if sparse and not effect else 2):
            text = f"{label} began to move within {max(lag, 0):.1f} h of it"
            s.checks["output"] = Check("for", text, s.evidence[:1], coincidence=True)
        elif lag > 6 and (not sparse or steps > 4):
            s.checks["output"] = Check("against", f"{label} stayed normal for {lag:.0f} h after it", s.evidence[:1])
    elif s.checks["output"].result == "unknown" and bundle.signal and bundle.signal.kind == "job_failure":
        fine = [r for r in _signal_runs(bundle) if s.ts < r.started_at <= observed and not failed(r.status)]
        if len(fine) >= 2 and det.onset and fine[-1].started_at <= det.onset:
            text = f"{fine[0].job} still succeeded {len(fine)} times after this change before it began to fail"
            s.checks["output"] = Check("against", text, [fine[0].evidence_id, fine[-1].evidence_id])
    if effect:
        s.checks["effect"] = Check("for", effect, [change.diff_evidence_id or change.evidence_id] if change else s.evidence[:1])


def only_close_in_time(s: Suspect) -> bool:
    """Nothing ties this suspect to the failure except that it came just before it."""
    return set(s.supports()) == {"timing", "output"} and s.checks["output"].coincidence


def _hours_moved(det: Detection) -> float | None:
    """How far a time of day moved, when the figure of the symptom is one."""
    usual = (det.baseline or {}).get("median")
    if det.series is None or det.deviation is None or not isinstance(usual, float) or not 0 < usual < 24:
        return None
    return det.deviation * usual


def score(s: Suspect) -> float:
    total = 0.0
    for name, check in s.checks.items():
        plus, minus = WEIGHTS[name]
        total += plus if check.result == "for" else minus if check.result == "against" else 0.0
    if s.source in ("data_shift", "error_burst", "run_failures", "log_event"):
        total -= DERIVED_PENALTY
    if any(check.decisive for check in s.checks.values()):  # a job that worked until the change and never after it
        total += 1.0
    return total


def _timing(s: Suspect, onset: datetime | None, cfg: AlibiConfig) -> Check:
    if s.ts is None or onset is None:
        return Check("unknown", "time of the change is unknown")
    delta = (onset - s.ts).total_seconds() / 60
    if delta < -15:
        return Check("against", f"happened {abs(delta):.0f} min after the symptom began ({iso(onset)})", s.evidence[:1])
    if delta > cfg.investigate.lookback_hours * 60:
        return Check("neutral", f"{delta / 60:.0f} h before onset, outside the lookback window")
    return Check("for", f"{delta:.0f} min before the symptom began ({iso(onset)})", s.evidence[:1])


def _lineage(s: Suspect, det: Detection, graph: Lineage) -> Check:
    if graph.empty and det.signal_node and norm(s.component) == det.signal_node:
        return Check("for", f"it is on {s.component}, the component that raised the signal", s.evidence[:1])
    if graph.empty:
        return Check("unknown", NO_LINEAGE)
    if not det.signal_node or det.signal_node not in graph.names:
        return Check("unknown", UNMAPPED[1])
    if s.node is None:
        return Check("unknown", f"component {s.component!r} is not in the lineage")
    dist = dict(graph.upstream(det.signal_node))
    if s.node in dist:
        ev = graph.path_evidence(s.node, det.signal_node)
        return Check("for", f"{graph.display(s.node)} is {dist[s.node]} step(s) upstream of {graph.display(det.signal_node)}", ev)
    return Check(
        "against",
        f"{graph.display(s.node)} is not upstream of {graph.display(det.signal_node)}",
        sorted(set(graph.evidence.values()))[:1],
    )


def _output_nodes(graph: Lineage, node: str, index: MetricIndex) -> list[str]:
    """The node itself if it has metrics, else the nearest downstream nodes (up to two steps) that do."""
    have = {graph.resolve(k.component) for k in index.series_keys() if k.component}
    if node in have:
        return [node]
    for depth in (1, 2):
        found = [n for n, d in graph.downstream(node) if d == depth and n in have]
        if found:
            return found
    return []


def _output(s: Suspect, det: Detection, graph: Lineage, index: MetricIndex, observed: datetime | None) -> Check:
    if s.source == "data_shift":
        return Check("for", "this suspect is the observed output shift itself", s.evidence)
    if s.node is None or observed is None or s.ts is None:
        return Check("unknown", "no component output metrics to examine")
    segment = det.series.segment if det.series else None
    keys = [k for n in _output_nodes(graph, s.node, index) for k in _series_for(index, graph, n, segment)]
    if not keys:
        return Check("unknown", f"no output metrics for {s.component}")
    if not any(s.ts <= p.ts <= observed for key in keys for p in index.series(key)):
        return Check("neutral", f"no output of {s.component} was measured between this change and the alert")
    start = s.ts - timedelta(hours=6)
    abnormal, normal, early = [], [], []
    for key in keys:
        f = index.analyse(key, start, observed, None)
        if f.no_data:
            continue
        if f.anomalous and f.onset and f.onset < s.ts - timedelta(minutes=30):
            early.append(f)
        elif f.anomalous:
            abnormal.append(f)
        else:
            normal.append(f)
    if abnormal:
        x = abnormal[0]
        lag = (x.onset - s.ts).total_seconds() / 3600 if x.onset else 0
        if lag > 2.5:
            return Check(
                "against",
                f"{x.key.label()} stayed normal for {lag:.1f} h after this change before turning abnormal",
                list(x.evidence_ids),
            )
        return Check("for", f"{x.key.label()} turned abnormal at {iso(x.onset)} (peak z {x.peak_z})", list(x.evidence_ids))
    if early:
        x = early[0]
        return Check(
            "against", f"{x.key.label()} was already abnormal at {iso(x.onset)}, before this change", list(x.evidence_ids)
        )
    if not normal:
        return Check("unknown", f"no output of {s.component} could be compared with a baseline")
    labels = ", ".join(f.key.label() for f in normal[:3])
    return Check(
        "against",
        f"output stayed within normal range after the change ({labels})",
        [i for f in normal[:2] for i in f.evidence_ids],
    )


def _moved(f: Finding) -> float:
    return abs(f.last_value - f.baseline_median) if f.last_value is not None and f.baseline_median is not None else 0.0


def _control(s: Suspect, bundle: Bundle, det: Detection, index: MetricIndex, observed: datetime | None) -> Check:
    if not s.scope or s.source == "data_shift" or observed is None or s.ts is None:
        return Check("unknown", "no declared scope, so no control group")
    scope = {norm(x) for x in s.scope}
    if det.series is not None:
        keys = [k for k in index.find(det.series.metric, det.series.component) if k.segment]
        segments = {norm(k.segment): k for k in keys}
        if len(segments) < 2:
            return Check("unknown", "the symptom metric is not split by segment")
        treated = [k for n, k in segments.items() if n in scope]
        controls = [k for n, k in segments.items() if n not in scope]
        if not controls:
            return Check("unknown", "the change applies to every segment; no control group")
        sig_seg = norm(det.series.segment) if det.series.segment else None
        if sig_seg and sig_seg not in scope:
            return Check("against", f"scope {sorted(s.scope)} does not include the alerting segment {det.series.segment}")
        tf = [index.analyse(k, s.ts, observed, None) for k in treated]
        every = [index.analyse(k, s.ts, observed, None) for k in controls]
        cf = [f for f in every if not f.no_data]
        unmeasured = ", ".join(f.key.segment for f in every if f.no_data)
        gap = f"; no data for {unmeasured}, left out" if unmeasured else ""
        t_bad = [f for f in tf if f.anomalous]
        # A peer that only wobbles while the affected segment collapses did not break.
        c_bad = [
            f
            for f in cf
            if f.anomalous and (f.baseline_median is None or _moved(f) >= ONSET_SHARE * max(map(_moved, t_bad), default=0.0))
        ]
        ev = [i for f in (t_bad[:1] + cf[:2]) for i in f.evidence_ids]
        if t_bad and not cf:
            return Check("unknown", f"no out-of-scope segment can be compared{gap}", ev)
        if t_bad and not c_bad:
            return Check(
                "for",
                f"in-scope {', '.join(f.key.segment for f in t_bad)} broke; out-of-scope "
                f"{', '.join(f.key.segment for f in cf)} stayed healthy{gap}",
                ev,
            )
        if c_bad and len(c_bad) * 2 >= len(cf):
            return Check("against", f"out-of-scope peers broke too ({', '.join(f.key.segment for f in c_bad)})", ev)
        return Check("neutral", "control comparison inconclusive", ev)
    return _control_runs(s, bundle, scope, observed)


def _control_runs(s: Suspect, bundle: Bundle, scope: set[str], observed: datetime) -> Check:
    runs = [r for r in bundle.runs if r.started_at and r.segment and s.ts <= r.started_at <= observed]
    if not runs:
        return Check("unknown", "no segment-level data for a control comparison")
    treated = [r for r in runs if norm(r.segment) in scope]
    controls = [r for r in runs if norm(r.segment) not in scope]
    if not treated or not controls:
        return Check("unknown", "no jobs outside the change's scope to compare against")
    skipped = sum(unsettled(r.status) for r in runs)
    left = f"; {skipped} run(s) with unknown or running status left out" if skipped else ""
    treated = [r for r in treated if not unsettled(r.status)]
    controls = [r for r in controls if not unsettled(r.status)]
    c_rate = sum(failed(r.status) for r in controls) / len(controls) if controls else None
    if not treated or not controls:
        if c_rate is not None and c_rate >= 0.5:
            return Check("against", f"jobs outside scope failed too ({c_rate:.0%}){left}", [controls[0].evidence_id])
        return Check("unknown", f"no finished runs on both sides of the change's scope to compare{left}")
    t_rate = sum(failed(r.status) for r in treated) / len(treated)
    ev = [r.evidence_id for r in [*(r for r in treated if failed(r.status))][:2]] + [controls[0].evidence_id]
    if t_rate >= 0.5 and c_rate <= 0.1:
        return Check(
            "for", f"in-scope jobs failed {t_rate:.0%} of runs; similar jobs outside scope failed {c_rate:.0%}{left}", ev
        )
    if c_rate >= 0.5:
        return Check("against", f"jobs outside scope failed too ({c_rate:.0%}){left}", ev)
    return Check("neutral", f"in-scope failure rate {t_rate:.0%} vs {c_rate:.0%} outside scope{left}", ev)


def _runs(s: Suspect, bundle: Bundle, graph: Lineage, observed: datetime | None) -> Check:
    if s.node is None or s.ts is None or observed is None:
        return Check("unknown", "")
    fails = [
        r
        for r in bundle.runs
        if r.started_at and s.ts <= r.started_at <= observed and failed(r.status) and (graph.resolve(r.job) == s.node)
    ]
    if s.scope:
        scoped = [r for r in fails if r.segment and norm(r.segment) in {norm(x) for x in s.scope}]
        fails = scoped or fails
    if len(fails) >= 2:
        return Check(
            "for",
            f"{len(fails)} failed runs of {fails[0].job} after this change ({fails[0].error[:80]})",
            [r.evidence_id for r in fails[:2]],
        )
    if fails:
        return Check(
            "neutral", f"only one failed run of {fails[0].job} after this change, too few to count", [fails[0].evidence_id]
        )
    return Check("neutral", "no job failures on this component after the change")


_WORD = re.compile(r"<[A-Z_]+_\d+>|[A-Za-z0-9][\w]*")
_NUMBER = re.compile(r"(?<![\w.])(?:\d{4,6}|[45]\d\d|\d+\.\d+\.\d+)(?![\w.])")  # ports, HTTP errors, versions
_QUOTED = re.compile(r"[\"'`](\w+)[\"'`]")  # what a parser quotes back, as in: no column named "x"
_REGION = re.compile(r"(?i)(?<![\w-])(?:us|eu|uk|ap|sa|ca|me|af|asia|europe|australia)(?:-[a-z]+)?-\d(?![\w-])")  # us-east-1
_YEAR = re.compile(r"^(?:19|20)\d\d$")
_CHANGED_LINE = re.compile(r"^[+-](?![+-]{2}).*$", re.M)


def _specific(text: str) -> dict[str, str]:
    """Words that identify one thing: names with an underscore, values with a unit, masked identities."""
    words = {w for w in _WORD.findall(text) if len(w) >= 4}
    named = {w for w in words if w.startswith("<") or "_" in w or (re.search(r"\d", w) and re.search(r"[A-Za-z]", w))}
    named |= {w for w in _QUOTED.findall(text) if len(w) >= 3}
    named |= set(_REGION.findall(text))
    named |= {w for w in _NUMBER.findall(text) if not _YEAR.match(w)}
    return {w.lower(): w for w in sorted(named)}


def explained_bursts(suspects: list[Suspect], failed_job: str | None = None) -> None:
    """Errors that name what a recorded change altered are its effect, so they step back behind that change.

    ``failed_job`` is the job that the alert is about, if it is about one. When a change is named by that job's own error,
    and the job worked until then, changes that only fit an error somewhere else step back as well.
    """
    causes = [s for s in suspects if s.source in ("change", "event") and s.checks["timing"].result == "for"]
    broken = {norm(c.about) for s in causes if (c := s.checks.get("wording")) and c.result == "for" and c.about}
    for s in suspects:
        if s.source in SYMPTOM_SOURCES and norm(s.component) in broken:
            s.score -= EXPLAINED_PENALTY
    if failed_job is None:
        return
    named = [s for s in causes if (w := s.checks.get("wording")) and w.decisive and norm(w.about or "") == norm(failed_job)]
    if named:
        limit = max(s.score for s in named) - 0.5
        for s in suspects:
            if s not in named and s.checks["control"].result != "for":
                s.score = min(s.score, limit)


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _signal_runs(bundle: Bundle) -> list:
    job = norm(bundle.signal.component) if bundle.signal else ""
    return sorted((r for r in bundle.runs if r.started_at and norm(r.job) == job), key=lambda r: r.started_at)


def _still_working(s: Suspect, bundle: Bundle, det: Detection, observed: datetime) -> set[str]:
    """What the log still reports without an error after the failure began. A thing that goes on working did not break."""
    since = max(s.ts, det.onset) if s.ts and det.onset else s.ts
    if since is None:
        return set()
    reasons = " ".join(ln.context for ln in bundle.logs if ln.level in ("ERROR", "CRITICAL"))[:2_000_000]
    lines = [ln for ln in bundle.logs if ln.ts and since <= ln.ts <= observed and ln.level == "INFO"]
    lines = [ln for ln in lines if ln.message not in reasons]  # a line that explains an error is not a sign of health
    return set(_specific(" ".join(f"{ln.message} {ln.context}" for ln in lines)[:2_000_000]))


_REFUSED = re.compile(r"(?i)\b(?:response|status|code|http)\D{0,12}[45]\d\d\b|timed? ?out|refused|denied|unreachable")


def _is_trouble(ln: LogLine) -> bool:
    """Tools that will try again log a refused request as a warning."""
    return ln.level in ("ERROR", "CRITICAL") or (ln.level == "WARN" and _REFUSED.search(ln.message) is not None)


def _wording(s: Suspect, bundle: Bundle, det: Detection, graph: Lineage, observed: datetime | None) -> Check:
    if s.source not in ("change", "event") or s.ts is None or observed is None:
        return Check("unknown", "")
    change = next((c for c in bundle.changes if c.id == s.id), None)
    text, edited = s.summary, ""
    if change:
        edited = " ".join(_CHANGED_LINE.findall(change.diff[:20000]))
        edited += f" {change.summary}" if change.kind == "schema" else ""  # a published schema is all content
        text += f" {change.before or ''} {change.after or ''} {edited}"
    lines = bundle.logs + [LogLine(r.evidence_id, r.started_at, None, "ERROR", r.job, r.error) for r in bundle.runs if r.error]
    # An error is old news if it also came up while the job worked. The same error in an earlier outage doesn't make it so.
    outages = [(norm(r.job), r.started_at, r.ended_at or r.started_at) for r in bundle.runs if r.started_at and failed(r.status)]
    in_outage = {
        ln.evidence_id for ln in lines if ln.ts and any(j == norm(ln.component) and t0 <= ln.ts <= t1 for j, t0, t1 in outages)
    }
    before = {template(ln.message) for ln in lines if ln.ts and ln.ts < s.ts and ln.evidence_id not in in_outage}
    feeds = {n for n, _ in graph.upstream(det.signal_node)} if det.signal_node else set()
    new = [ln for ln in lines if ln.ts and s.ts <= ln.ts <= observed and _is_trouble(ln) and template(ln.message) not in before]
    new = [ln for ln in new if not feeds or graph.resolve(ln.component) in feeds]
    pointed = quoted_lines(bundle) if graph.empty else []  # the lines with the very figure that was reported
    new += [ln for ln in pointed if ln.ts and s.ts <= ln.ts <= observed and ln not in new]
    works = _still_working(s, bundle, det, observed) if graph.empty else set()
    parts = {norm(x) for x in (*graph.names, *(ln.component for ln in new), *(r.job for r in bundle.runs))}
    touched = _specific(text) | {w.lower(): w for w in _WORD.findall(edited)}  # once: it is the same for every line
    for ln in new:
        named = _specific(f"{ln.message} {ln.context}")
        shared = [named[w] for w in sorted(named) if w in touched and (norm(w) not in parts or w.startswith("<"))]
        provider = (s.component, s.summary.split(":")[0]) if s.source == "event" else ()
        provider = tuple(p for p in provider if p and len(norm(p)) >= 5 and norm(p) not in parts)
        shared += [p for p in provider if norm(p).replace("_", "") in _squash(ln.message)][:1]
        shared = [w for w in shared if w.lower() not in works]
        shared += [f for f in (change.files if change else []) if "/" in f and f.lower() in ln.message.lower()][:1]
        if not shared:
            continue
        if ln in pointed:
            detail = f"the line with the reported figure names {', '.join(shared[:3])}, which this change touched"
            return Check("for", detail, [ln.evidence_id, *s.evidence[:1]], ln.component)
        runs = [r for r in bundle.runs if r.started_at and r.started_at <= observed and norm(r.job) == norm(ln.component)]
        open_after = any(r.started_at >= s.ts and unsettled(r.status) for r in runs)  # one of these may have worked
        runs = [r for r in runs if not unsettled(r.status)]
        worked = [r for r in runs if r.started_at < s.ts and not failed(r.status)]
        broke = [r for r in runs if r.started_at >= s.ts and failed(r.status)]
        fine_after = [r for r in runs if r.started_at >= s.ts and not failed(r.status)]
        detail = f"the new error in {ln.component} names {', '.join(shared[:3])}, which this change touched"
        ids = [ln.evidence_id, *s.evidence[:1]]
        if worked and broke and not fine_after and not open_after:
            detail += f"; {ln.component} worked in {len(worked)} run(s) before the change and in none after it"
            ids += [worked[-1].evidence_id, broke[0].evidence_id]
            return Check("for", detail, ids, ln.component, decisive=True)
        return Check("for", detail, ids, ln.component)
    return Check("neutral", "no new error names anything this change altered")
