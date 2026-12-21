"""One timeline across every source, in UTC, keeping each original timestamp string."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from alibi.bundle.records import Bundle
from alibi.detect.detector import failed
from alibi.timeutil import iso

_TEMPLATE = re.compile(r"\d+")


@dataclass(frozen=True)
class TimelineEntry:
    ts: datetime
    ts_raw: str | None
    source: str
    kind: str
    component: str | None
    text: str
    evidence_id: str


def template(message: str) -> str:
    return _TEMPLATE.sub("#", message)[:120]


def build_timeline(bundle: Bundle, start: datetime, end: datetime, extra: list[TimelineEntry]) -> list[TimelineEntry]:
    out: list[TimelineEntry] = list(extra)
    sig = bundle.signal
    if sig and sig.observed_at:
        out.append(
            TimelineEntry(sig.observed_at, sig.observed_at_raw, "signal", "signal", sig.component, sig.name, sig.evidence_id)
        )
    for a in bundle.alerts:
        if a.fired_at and start <= a.fired_at <= end:
            out.append(
                TimelineEntry(a.fired_at, a.fired_at_raw, "alerts", "alert", a.component, f"{a.name}: {a.message}", a.evidence_id)
            )
    for c in bundle.changes:
        if c.ts and start <= c.ts <= end:
            out.append(
                TimelineEntry(c.ts, c.ts_raw, "changes", f"change:{c.kind}", c.component, f"{c.id}: {c.summary}", c.evidence_id)
            )
    for e in bundle.events:
        if e.ts and start <= e.ts <= end:
            out.append(
                TimelineEntry(
                    e.ts,
                    e.ts_raw,
                    "events",
                    "external_event",
                    e.component or e.service,
                    f"{e.service}: {e.summary} ({e.status})",
                    e.evidence_id,
                )
            )
    for m in bundle.maintenance:
        if m.end >= start and m.start <= end:
            out.append(
                TimelineEntry(m.start, None, "maintenance", "maintenance", ", ".join(m.components), m.reason, m.evidence_id)
            )
    for r in bundle.runs:
        if r.started_at and start <= r.started_at <= end and failed(r.status):
            out.append(
                TimelineEntry(
                    r.started_at, None, "runs", "run_failure", r.job, f"{r.job} {r.status}: {r.error}"[:200], r.evidence_id
                )
            )
    out.extend(_log_bursts(bundle, start, end))
    out.sort(key=lambda e: (e.ts, e.kind, e.evidence_id))
    return out


def _log_bursts(bundle: Bundle, start: datetime, end: datetime) -> list[TimelineEntry]:
    """Collapse repeated WARN/ERROR lines into one entry per (component, message template, hour)."""
    groups: dict[tuple[str, str, str, datetime], list] = {}
    for ln in bundle.logs:
        if ln.ts is None or not (start <= ln.ts <= end) or ln.level not in ("WARN", "ERROR", "CRITICAL"):
            continue
        hour = ln.ts.replace(minute=0, second=0, microsecond=0)
        groups.setdefault((ln.component or "", ln.level, template(ln.message), hour), []).append(ln)
    out = []
    for (comp, level, _, _), lines in groups.items():
        first = lines[0]
        text = first.message if len(lines) == 1 else f"{len(lines)}x {level}: {first.message}"
        out.append(TimelineEntry(first.ts, first.ts_raw, "logs", f"log:{level.lower()}", comp, text[:300], first.evidence_id))
    return out


def window(onset: datetime | None, observed: datetime | None, lookback_hours: int) -> tuple[datetime, datetime]:
    end = observed or onset or datetime.now().astimezone()
    anchor = onset or end
    return anchor - timedelta(hours=lookback_hours), end + timedelta(hours=1)


def describe(e: TimelineEntry) -> str:
    return f"{iso(e.ts)} [{e.kind}] {e.component or ''} {e.text}"
