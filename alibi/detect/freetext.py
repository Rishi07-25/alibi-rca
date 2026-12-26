"""Turn a free-text incident description into a signal that detection can test against the data.

The text only says where to look. Names are matched against what the bundle itself contains (metric, component and
segment names), and the value always comes from the metric data, never from the text. When nothing matches, the signal
is left unresolved, so detection reports insufficient data instead of guessing.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime

from alibi.bundle.records import Bundle, Signal
from alibi.detect.stats import MetricIndex, SeriesKey
from alibi.evidence import EvidenceStore
from alibi.investigate.lineage import Lineage, norm
from alibi.timeutil import iso

DROP_WORDS = {"drop", "dropped", "dropping", "fall", "fell", "falling", "fallen", "collapse", "collapsed", "low", "lower"}
DROP_WORDS |= {"below", "decline", "declined", "decrease", "decreased", "down", "missing", "fewer"}
RISE_WORDS = {"spike", "spiked", "rise", "rose", "rising", "risen", "high", "higher", "above", "increase", "increased", "surge"}
FAIL_WORDS = {"fail", "failed", "failing", "failure", "crash", "crashed", "timeout", "aborted", "killed"}
MIN_NAME_MATCH = 0.5  # share of a metric name's words that the text must contain


def resolve_free_text(sig: Signal, bundle: Bundle, index: MetricIndex, graph: Lineage, store: EvidenceStore) -> Signal:
    words = _words(sig.message)
    direction = _direction(words)
    component = _component(words, bundle, graph)
    key, observed_at = _series(sig, words, index, component, direction)
    if key is not None and observed_at is not None:
        point = index.point_at(key, observed_at)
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
        _record(store, sig, f"free text read as {key.label()} at {iso(observed_at)} ({time_basis})")
        return resolved
    job = _failed_job(words, bundle)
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
    keys = [k for k in index.series_keys() if "_" in k.metric and re.search(rf"(?<!\w){re.escape(k.metric)}(?!\w)", text)]
    same = [k for k in keys if norm(k.component) == norm(sig.component)] or keys
    if not same:
        return sig
    if sig.segment:
        same = [k for k in same if norm(k.segment) == norm(sig.segment)] or same
    direction = _direction(_words(text))
    key = max(same, key=lambda k: (_abnormality(index, k, sig.observed_at, direction), k.label()))
    point = index.point_at(key, sig.observed_at)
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


def _words(text: str) -> set[str]:
    return set(norm(text).split("_"))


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
    for key in keys:
        if segments and key.segment not in segments:
            continue
        parts = norm(key.metric).split("_")
        name_match = sum(p in words for p in parts) / len(parts)
        same_component = component is not None and norm(key.component) == norm(component)
        if name_match < MIN_NAME_MATCH:
            continue
        at = sig.observed_at or index.series(key)[-1].ts
        ranked.append((name_match, same_component, _abnormality(index, key, at, direction), key.label(), key, at))
    if not ranked:
        return None, None
    best = max(ranked, key=lambda r: r[:4])
    return best[4], best[5]


def _names_segment(segment: str, text: str) -> bool:
    """Short codes must match in their own case, so a segment called IN is not found in 'in the morning'."""
    flags = 0 if len(segment) <= 3 else re.IGNORECASE
    return re.search(rf"(?<!\w){re.escape(segment)}(?!\w)", text, flags) is not None


def _abnormality(index: MetricIndex, key: SeriesKey, at: datetime, direction: str | None) -> float:
    point, baseline = index.point_at(key, at), index.baseline(key, at)
    if point is None or baseline is None:
        return 0.0
    z = baseline.z(point.value)
    return {"drop": -z, "rise": z}.get(direction or "", abs(z))


def _failed_job(words: set[str], bundle: Bundle) -> tuple[str, datetime] | None:
    if not words & FAIL_WORDS:
        return None
    runs = [r for r in bundle.runs if r.started_at and set(norm(r.job).split("_")) <= words]
    if not runs:
        return None
    last = max(runs, key=lambda r: (len(norm(r.job).split("_")), r.started_at))
    return last.job, last.started_at


def _record(store: EvidenceStore, sig: Signal, text: str) -> None:
    store.derived("signal:resolved", text, [sig.evidence_id])
