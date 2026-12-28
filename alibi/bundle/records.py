"""Normalised records built from bundle files. Every record carries the evidence ID it came from."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, tzinfo

# Statuses that do not say how a run ended: still going, or not read.
UNSETTLED = frozenset(
    "unknown none null running inprogress pending queued scheduled started starting submitted waiting working active "
    "deferred restarting upforretry upforreschedule".split()
)


def unsettled(status: str) -> bool:
    """True when a run is neither a success nor a failure yet, as far as the bundle shows."""
    letters = re.sub(r"[^a-z]", "", status.lower())
    return not letters or letters in UNSETTLED


@dataclass
class Signal:
    evidence_id: str
    kind: str  # metric | job_failure | error_alert | other
    observed_at: datetime | None
    observed_at_raw: str | None
    component: str | None = None
    metric: str | None = None
    segment: str | None = None
    value: float | None = None
    threshold: float | None = None
    direction: str | None = None  # drop | rise | None
    message: str = ""
    name: str = ""
    free_text: bool = False  # a plain description, resolved against the bundle before detection


@dataclass
class Alert:
    evidence_id: str
    name: str
    component: str | None
    fired_at: datetime | None
    fired_at_raw: str | None
    severity: str | None
    message: str
    over: bool = False  # the tool says that it was closed


@dataclass
class LogLine:
    evidence_id: str
    ts: datetime | None
    ts_raw: str | None
    level: str
    component: str | None
    message: str
    context: str = ""  # lines of a stack trace, or the other fields of a structured record


@dataclass
class MetricPoint:
    evidence_id: str
    ts: datetime
    metric: str
    value: float
    component: str | None = None
    segment: str | None = None


@dataclass
class RunRecord:
    evidence_id: str
    job: str
    started_at: datetime | None
    ended_at: datetime | None
    status: str
    error: str = ""
    rows: float | None = None
    segment: str | None = None


@dataclass
class Change:
    evidence_id: str
    id: str
    ts: datetime | None
    ts_raw: str | None
    kind: str
    component: str | None
    summary: str
    author: str = ""
    scope: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    diff: str = ""
    diff_evidence_id: str | None = None
    before: str | None = None
    after: str | None = None


@dataclass
class ExternalEvent:
    evidence_id: str
    id: str
    ts: datetime | None
    ts_raw: str | None
    end: datetime | None
    service: str | None
    component: str | None
    status: str
    summary: str
    scope: list[str] = field(default_factory=list)


@dataclass
class Maintenance:
    evidence_id: str
    start: datetime
    end: datetime
    components: list[str]
    reason: str


@dataclass
class PastIncident:
    evidence_id: str
    id: str
    summary: str
    root_cause: str


@dataclass
class CatalogEntry:
    """What the business says about one component: how critical it is and who depends on it."""

    evidence_id: str
    component: str
    tier: str | None
    customer_facing: bool | None
    sla: str | None
    impact: str | None
    owner: str | None = None


@dataclass
class CalendarEntry:
    """A day or time that a calendar marks, such as a public holiday. It says nothing about systems by itself."""

    evidence_id: str
    title: str
    start: datetime
    end: datetime


@dataclass
class FileNote:
    path: str
    kind: str
    reason: str


@dataclass
class Bundle:
    name: str
    signal: Signal | None = None
    alerts: list[Alert] = field(default_factory=list)
    logs: list[LogLine] = field(default_factory=list)
    metrics: list[MetricPoint] = field(default_factory=list)
    runs: list[RunRecord] = field(default_factory=list)
    lineage: list[tuple[str, str, str]] = field(default_factory=list)  # (upstream, downstream, evidence_id)
    changes: list[Change] = field(default_factory=list)
    events: list[ExternalEvent] = field(default_factory=list)
    maintenance: list[Maintenance] = field(default_factory=list)
    incidents: list[PastIncident] = field(default_factory=list)
    catalog: list[CatalogEntry] = field(default_factory=list)
    calendar: list[CalendarEntry] = field(default_factory=list)
    run_numbers: list[MetricPoint] = field(default_factory=list)  # figures in a run history, such as rows loaded
    time_styles: dict[str, tuple[tzinfo | None, bool]] = field(default_factory=dict)  # per file: stated zone, month first
    config_files: list[str] = field(default_factory=list)
    schema_files: list[str] = field(default_factory=list)
    sql_files: list[str] = field(default_factory=list)
    replay_files: list[str] = field(default_factory=list)
    files: list[FileNote] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    assumed_utc_sources: list[str] = field(default_factory=list)
    local_time_sources: dict[str, str] = field(default_factory=dict)  # files read in the zone that the other files name
    used_local_time: set[str] = field(default_factory=set)

    def present(self) -> dict[str, bool]:
        return {
            "signal": self.signal is not None,
            "alerts": bool(self.alerts),
            "logs": bool(self.logs),
            "metrics": bool(self.metrics),
            "run_history": bool(self.runs),
            "lineage": bool(self.lineage),
            "config": bool(self.config_files),
            "schemas": bool(self.schema_files),
            "changes": bool(self.changes),
            "external_events": bool(self.events),
            "maintenance_calendar": bool(self.maintenance),
            "past_incidents": bool(self.incidents),
            "service_catalog": bool(self.catalog),
            "replay_material": bool(self.replay_files),
        }
