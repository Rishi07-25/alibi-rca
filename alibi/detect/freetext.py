"""Turn a free-text incident description into a signal that detection can test against the data.

The text only says where to look. Names are matched against what the bundle itself contains (metric, component and
segment names), and the value always comes from the metric data, never from the text. When nothing matches, the signal
is left unresolved, so detection reports insufficient data instead of guessing.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta

from alibi.bundle.prose import plain, quoted_numbers
from alibi.bundle.records import Bundle, LogLine, RunRecord, Signal, unsettled
from alibi.detect.derived import derived_series
from alibi.detect.stats import MetricIndex, SeriesKey
from alibi.evidence import EvidenceStore
from alibi.investigate.lineage import Lineage, norm
from alibi.timeutil import iso

DROP_WORDS = {"drop", "dropped", "dropping", "fall", "fell", "falling", "fallen", "collapse", "collapsed", "low", "lower"}
DROP_WORDS |= {"below", "decline", "declined", "decrease", "decreased", "down", "missing", "fewer"}
RISE_WORDS = {"spike", "spiked", "rise", "rose", "rising", "risen", "high", "higher", "above", "increase", "increased", "surge"}
FAIL_WORDS = {"fail", "failed", "failing", "failure", "crash", "crashed", "timeout", "aborted", "killed"}
FAR_OFF = 2.0  # how many times the usual alarm threshold a series must exceed to be picked without being named
_LONG_NUMBER = re.compile(r"(?<![\w.])\d{5,15}(?:\.\d+)?(?![\w.])")
MIN_NAME_MATCH = 0.5  # share of a metric name's words that the text must contain


def resolve_free_text(sig: Signal, bundle: Bundle, index: MetricIndex, graph: Lineage, store: EvidenceStore) -> Signal:
    words = _words(sig.message)
    direction = _direction(words)
    component = _component(words, bundle, graph)
    how = "named in the text"
    key, observed_at = _quoted_value(sig, index), sig.observed_at
    if key is not None:
        how = "whose value the text quotes"
    else:
        key, observed_at = _series(sig, words, index, component, direction)
    job = _failed_job(words, bundle) if key is None else None
    if key is None and job is None:
        job = _newly_broken_job(words, bundle, sig.observed_at)
    index.add(derived_series(bundle.metrics))
    if key is None and job is None:
        key, observed_at = _furthest_off(sig, index, direction), sig.observed_at
        how = "not named in the text, but the figure furthest from its usual value at that time"
    elif key is not None and observed_at is not None and not _names_in_full(key, sig.message):
        other = _same_table_or_job(sig, bundle, index, key, observed_at, direction)
        if other is not None:
            how = f"since {key.label()}, which the text names, is at its usual value"
            key, observed_at = other
    if key is not None and observed_at is not None:
        point = index.latest(key, observed_at)
        time_basis = "time given in the text" if sig.observed_at else "no time in the text, so the latest data point is assumed"
        resolved = replace(
            sig,
            kind="metric",
            observed_at=observed_at,
            observed_at_raw=sig.observed_at_raw or iso(observed_at),
            metric=key.metric,
            component=key.component,
            segment=key.segment,
            value=point.value if point else None,
            direction=direction,
        )
        _record(store, sig, f"free text read as {key.label()} at {iso(observed_at)} ({time_basis}); {how}")
        return resolved
    if job is not None:
        name, started = job
        _record(store, sig, f"free text read as a failure of job {name}")
        observed = sig.observed_at or started
        return replace(
            sig, kind="job_failure", component=name, observed_at=observed, observed_at_raw=sig.observed_at_raw or iso(observed)
        )
    if component is not None:
        _record(store, sig, f"free text read as a problem in component {component}")
    return replace(sig, component=component)


def resolve_named_metric(sig: Signal, index: MetricIndex, store: EvidenceStore) -> Signal:
    """An alert that names a metric in full, but carries no value of it, is about that metric."""
    if sig.observed_at is None:
        return sig
    text = f"{sig.name} {sig.message}"
    direction = _direction(_words(text))
    keys = [k for k in index.series_keys() if "_" in k.metric and re.search(rf"(?<!\w){re.escape(k.metric)}(?!\w)", text)]
    keys = keys or _by_rare_word(text, index, sig.observed_at, direction)
    quoted = _quoted_value(sig, index) if not keys else None
    keys = keys or ([quoted] if quoted else [])
    same = [k for k in keys if norm(k.component) == norm(sig.component)] or keys
    if not same:
        return sig
    if sig.segment:
        same = [k for k in same if norm(k.segment) == norm(sig.segment)] or same
    key = max(same, key=lambda k: (_abnormality(index, k, sig.observed_at, direction), k.label()))
    point = index.latest(key, sig.observed_at)
    if point is None:
        return sig
    _record(store, sig, f"the alert names {key.label()}, whose value at {iso(sig.observed_at)} is {point.value:.4g}")
    return replace(
        sig,
        kind="metric",
        metric=key.metric,
        component=key.component or sig.component,
        segment=key.segment,
        value=point.value,
        direction=direction,
    )


_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+")


def resolve_metric_expression(sig: Signal, index: MetricIndex, store: EvidenceStore) -> Signal:
    """Monitors name a figure as SUM(net_total) or avg(last_5m):app.queue_size{env:x}. Find the series that is meant.

    Only a name in the expression counts, whole or as the end of the longer one, never just a number that fits.
    """
    if sig.observed_at is None or not sig.metric:
        return sig
    spoken = {norm(w) for w in _IDENTIFIER.findall(sig.metric)}
    names = {k: norm(k.metric) for k in index.series_keys()}
    keys = [k for k, name in names.items() if name in spoken]
    keys = keys or [k for k, name in names.items() if any(name.endswith(f"_{w}") or w.endswith(f"_{name}") for w in spoken)]
    if sig.segment:
        keys = [k for k in keys if not k.segment or norm(k.segment) == norm(sig.segment)]
    if not keys:
        return sig
    key = max(keys, key=lambda k: (_abnormality(index, k, sig.observed_at, sig.direction), k.label()))
    point = index.latest(key, sig.observed_at)
    if point is None:
        return sig
    _record(store, sig, f"{sig.metric} read as {key.label()}, whose value at {iso(point.ts)} is {point.value:.4g}")
    return replace(sig, metric=key.metric, component=key.component or sig.component, segment=key.segment, value=point.value)


def _by_rare_word(text: str, index: MetricIndex, at: datetime, direction: str | None) -> list[SeriesKey]:
    """Series that share an unusual word with the alert, such as a mount point or a queue, and are clearly off."""
    spoken = {w for w in _words(text) if len(w) >= 5}
    metrics = {k.metric for k in index.series_keys()}
    words = {m: {w for w in norm(plain(m)).split("_") if len(w) >= 5} for m in metrics}
    rare = {w for w in spoken if 0 < sum(w in ws for ws in words.values()) * 2 <= len(metrics)}
    named = [k for k in index.series_keys() if words[k.metric] & rare]
    return [k for k in named if _abnormality(index, k, at, direction) >= FAR_OFF * index.cfg.robust_z_threshold]


def _words(text: str) -> set[str]:
    return set(norm(plain(text)).split("_"))


def _quoted_value(sig: Signal, index: MetricIndex) -> SeriesKey | None:
    """The series that holds a number written in the text. The number only points at the data, which is then tested."""
    if sig.observed_at is None:
        return None
    found: dict[SeriesKey, int] = {}
    for value, decimals in quoted_numbers(sig.message):
        for key in index.series_keys():
            recent = index.series(key)[-14:]
            if any(p.ts <= sig.observed_at and round(p.value, decimals) == value for p in recent):
                found[key] = found.get(key, 0) + 1
    if not found:
        return None
    return max(found, key=lambda k: (found[k], _abnormality(index, k, sig.observed_at, None), k.label()))


def quoted_lines(bundle: Bundle) -> list[LogLine]:
    """Log lines that hold a figure which the report itself names, to the last digit."""
    sig = bundle.signal
    wanted = {v for v, _ in quoted_numbers(sig.message) if v >= 10_000} if sig and sig.free_text else set()
    if not wanted:
        return []
    found = [ln for ln in bundle.logs if any(float(n) in wanted for n in _LONG_NUMBER.findall(ln.message))]
    return found if len(found) <= 5 else []


def _furthest_off(sig: Signal, index: MetricIndex, direction: str | None) -> SeriesKey | None:
    """For a report that names no figure: the one that is clearly and by far out of line at the time of the report."""
    if sig.observed_at is None:
        return None
    ranked = [(_abnormality(index, k, sig.observed_at, direction), k.label(), k) for k in index.series_keys()]
    best = max(ranked, key=lambda r: r[:2], default=None)
    return best[2] if best and best[0] >= FAR_OFF * index.cfg.robust_z_threshold else None


def _direction(words: set[str]) -> str | None:
    drop, rise = bool(words & DROP_WORDS), bool(words & RISE_WORDS)
    if drop == rise:
        return None
    return "drop" if drop else "rise"


def _component(words: set[str], bundle: Bundle, graph: Lineage) -> str | None:
    names = {*graph.names.values(), *(m.component for m in bundle.metrics if m.component), *(r.job for r in bundle.runs)}
    named = [n for n in names if set(norm(n).split("_")) <= words]
    return max(named, key=lambda n: (len(norm(n).split("_")), len(n), n), default=None)


def _series(
    sig: Signal, words: set[str], index: MetricIndex, component: str | None, direction: str | None
) -> tuple[SeriesKey | None, datetime | None]:
    """The best-named series; ties between segments go to the one furthest from its own baseline."""
    ranked: list[tuple[float, bool, float, str, SeriesKey, datetime]] = []
    keys = index.series_keys()
    segments = {k.segment for k in keys if k.segment and _names_segment(k.segment, sig.message)}
    if len(segments) > 1 and any(k.segment is None for k in keys):  # several places at once: look at the total first
        segments = {None}
    for key in keys:
        if segments and key.segment not in segments:
            continue
        parts = norm(plain(key.metric)).split("_")
        with_table = [*parts, *norm(plain(key.component or "")).split("_")]
        name_match = max(sum(p in words for p in names) / len(names) for names in (parts, with_table))
        same_component = component is not None and norm(key.component) == norm(component)
        if name_match < MIN_NAME_MATCH:
            continue
        at = sig.observed_at or index.series(key)[-1].ts
        ranked.append((name_match, same_component, _abnormality(index, key, at, direction), key.label(), key, at))
    if not ranked:
        return None, None
    best = max(ranked, key=lambda r: r[:4])
    return best[4], best[5]


def _names_in_full(key: SeriesKey, text: str) -> bool:
    """Someone who writes a figure by its exact column name means that figure, so a different one must not be judged in its place."""
    return "_" in key.metric and re.search(rf"(?<!\w){re.escape(key.metric)}(?!\w)", text) is not None


def _names_segment(segment: str, text: str) -> bool:
    """Short codes must match in their own case, so a segment called IN is not found in 'in the morning'."""
    flags = 0 if len(segment) <= 3 else re.IGNORECASE
    return re.search(rf"(?<!\w){re.escape(segment)}(?!\w)", text, flags) is not None


def _abnormality(index: MetricIndex, key: SeriesKey, at: datetime, direction: str | None) -> float:
    point = index.latest(key, at)
    baseline = index.baseline(key, point.ts) if point else None
    if point is None or baseline is None:
        return 0.0
    z = baseline.z(point.value)
    return {"drop": -z, "rise": z}.get(direction or "", abs(z))


def _same_table_or_job(
    sig: Signal, bundle: Bundle, index: MetricIndex, key: SeriesKey, at: datetime, direction: str | None
) -> tuple[SeriesKey, datetime] | None:
    """When the named figure looks normal, another one of the same table, or of the job runs, may be the broken one."""
    limit = index.cfg.robust_z_threshold
    if _abnormality(index, key, at, direction) >= limit:
        return None
    runs = {(p.metric, p.component) for p in bundle.run_numbers}
    near = [k for k in index.series_keys() if k.component == key.component or (k.metric, k.component) in runs]
    ranked = [(_abnormality(index, k, at, direction), k.label(), k) for k in near]
    best = max(ranked, key=lambda r: r[:2], default=None)
    if best and best[0] >= FAR_OFF * limit:
        return best[2], at
    return _earlier_that_day(index, near, at, direction)


def _earlier_that_day(
    index: MetricIndex, keys: list[SeriesKey], at: datetime, direction: str | None
) -> tuple[SeriesKey, datetime] | None:
    """Figures per hour can be back to normal by the time someone writes, and still be wrong for the hours before."""
    limit, found = FAR_OFF * index.cfg.robust_z_threshold, []
    for key in keys:
        if index.is_sparse(key):
            continue
        recent = [p.ts for p in index.series(key) if at - timedelta(hours=24) <= p.ts <= at]
        off = [(_abnormality(index, key, t, direction), t) for t in recent]
        bad = [t for size, t in off if size >= limit]
        if len(bad) >= 2:
            found.append((max(off)[0], key.label(), key, bad[-1]))
    best = max(found, key=lambda r: r[:2], default=None)
    return (best[2], best[3]) if best else None


def _failed_job(words: set[str], bundle: Bundle) -> tuple[str, datetime] | None:
    if not words & FAIL_WORDS:
        return None
    runs = [r for r in bundle.runs if r.started_at and set(norm(r.job).split("_")) <= words]
    if not runs:
        return None
    last = max(runs, key=lambda r: (len(norm(r.job).split("_")), r.started_at))
    return last.job, last.started_at


def _newly_broken_job(words: set[str], bundle: Bundle, at: datetime | None) -> tuple[str, datetime] | None:
    """The job that used to work and has failed in every recent run. One that the text hints at goes first."""
    if at is None:
        return None
    by_job: dict[str, list[RunRecord]] = {}
    for r in bundle.runs:
        if r.started_at and r.started_at <= at and not unsettled(r.status):
            by_job.setdefault(r.job, []).append(r)
    found = []
    for job, runs in by_job.items():
        runs.sort(key=lambda r: r.started_at)  # type: ignore[arg-type,return-value]
        bad = [_failed(r) for r in runs]
        streak = next((i for i, b in enumerate(reversed(bad)) if not b), len(bad))
        before = bad[: len(bad) - streak]
        if streak >= 2 and len(before) >= 5 and sum(before) <= 0.2 * len(before):
            found.append((len(set(norm(job).split("_")) & words), streak, job, runs[-1].started_at))
    best = max(found, default=None)
    return (best[2], best[3]) if best else None


def _failed(r: RunRecord) -> bool:
    return any(w in r.status.lower() for w in ("fail", "error", "timeout", "timed_out", "killed", "abort", "cancel"))


def _record(store: EvidenceStore, sig: Signal, text: str) -> None:
    store.derived("signal:resolved", text, [sig.evidence_id])
