"""Incident builder: collects changes, logs, runs and events for one simulated incident, computes the
healthy and broken pipeline states by actually running the pipeline SQL, and writes the bundle.

Ground truth is written to a separate directory that the agent is never given.
"""

from __future__ import annotations

import json
import random
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

from simulator.platform import IST, PIPELINE, Platform, Snapshot, evaluate, metric_query, pipeline_sql, to_csv

Rows = list[dict[str, str]]


@dataclass
class Mutation:
    """How one change alters the pipeline. kind: sql | config | table."""

    kind: str
    target: str
    sql: Callable[[str], str] | None = None
    value: str | None = None
    rows: Callable[[Rows], Rows] | None = None


@dataclass
class ChangeSpec:
    id: str
    ts: datetime
    kind: str
    component: str
    summary: str
    author: str
    scope: list[str] = field(default_factory=list)
    diff: str | None = None
    diff_path: str | None = None
    before: str | None = None
    after: str | None = None
    mutation: Mutation | None = None
    replay_action: str | None = None
    is_cause: bool = False
    record: bool = True  # False for silent faults with no change record (e.g. a source data shift)
    match_component: str | None = None  # for replay entries that reference an agent-derived data-shift suspect


@dataclass
class LogSpec:
    file: str
    ts: datetime
    level: str
    component: str
    message: str
    style: str  # ist | utc | naive | json


@dataclass
class EventSpec:
    id: str
    ts: datetime
    end: datetime | None
    service: str
    component: str
    status: str
    summary: str
    scope: list[str]


@dataclass
class RunEffect:
    job: str
    start: datetime
    status: str
    error: str


@dataclass
class Incident:
    name: str
    p: Platform
    rng: random.Random
    signal_time: datetime
    onset: datetime
    fault_class: str
    fault_type: str
    snapshot: Snapshot
    changes: list[ChangeSpec] = field(default_factory=list)
    logs: list[LogSpec] = field(default_factory=list)
    events: list[EventSpec] = field(default_factory=list)
    run_effects: list[RunEffect] = field(default_factory=list)
    maintenance: list[dict[str, object]] = field(default_factory=list)
    replayable: bool = True
    expected_verdict: str = "incident"
    expected_level: str | None = None
    signal_kind: str = "metric"
    signal_job: str | None = None
    omit: set[str] = field(default_factory=set)  # bundle parts to leave out, e.g. {"changes", "logs"}
    weekday_dip: float = 0.0
    notes: list[str] = field(default_factory=list)
    extra_files: dict[str, str] = field(default_factory=dict)
    answer_key: int = 1  # 1: causes are the injected faults. 2: also any change measured to move the KPI materially
    measured: dict[str, dict[str, float]] = field(default_factory=dict)
    catalog: bool = False

    def is_visible(self, c: ChangeSpec) -> bool:
        """True when the agent can see this change under its own ID (a change record or an external event)."""
        return c.record or any(e.id == c.id for e in self.events)

    def hexid(self, n: int = 7) -> str:
        return "".join(self.rng.choice("0123456789abcdef") for _ in range(n))

    def author(self) -> str:
        first = self.rng.choice(["asha", "vikram", "meera", "arjun", "divya", "karthik", "sana", "rahul"])
        return f"{first}.{self.rng.choice(['iyer', 'rao', 'nair', 'shah', 'menon', 'gupta'])}@{self.p.partner if self.rng.random() < 0.2 else 'ace-logistics'}.example"

    def log(self, file: str, ts: datetime, level: str, component: str, message: str, style: str = "utc") -> None:
        self.logs.append(LogSpec(file, ts, level, component, message, style))

    # --- pipeline states -------------------------------------------------------------------------------

    def _apply(self, include: Callable[[ChangeSpec], bool]) -> tuple[dict[str, str], dict[str, str], Rows, Rows]:
        sql = pipeline_sql(self.p)
        config = dict(self.p.config)
        feed = [dict(r) for r in self.snapshot.feed]
        promises = [dict(r) for r in self.snapshot.promises]
        for ch in sorted(self.changes, key=lambda c: c.ts):
            m = ch.mutation
            if m is None or not include(ch):
                continue
            if m.kind == "sql" and m.sql:
                sql[m.target] = m.sql(sql[m.target])
            elif m.kind == "config" and m.value is not None:
                config[m.target] = m.value
            elif m.kind == "table" and m.rows:
                if m.target == "promises":
                    promises = m.rows(promises)
                else:
                    feed = m.rows(feed)
        return sql, config, feed, promises

    def measure(self, material: float) -> list[str]:
        """Answer key v2. Apply each change alone to the healthy state, and remove it alone from the broken state,
        using the simulator's own pipeline (not the bundle's replay material). A change that explains at least
        ``material`` of the KPI drop either way is a cause, whatever the scenario called it. Returns promoted IDs."""
        healthy, broken = (s[self.p.target]["kpi"] for s in self.states())
        symptom = healthy - broken
        promoted = []
        for c in self.changes:
            if c.mutation is None or abs(symptom) < 1e-6:
                continue
            alone = evaluate(self.p, *self._apply(lambda x, c=c: x is c))[self.p.target]["kpi"]
            without = evaluate(self.p, *self._apply(lambda x, c=c: x is not c))[self.p.target]["kpi"]
            inject, undo = (healthy - alone) / symptom, (without - broken) / symptom
            self.measured[c.id] = {"inject_share": round(inject, 4), "undo_share": round(undo, 4)}
            if not c.is_cause and max(inject, undo) >= material:
                c.is_cause = True
                promoted.append(c.id)
        if promoted:
            self.notes.append(f"answer key v2: {', '.join(promoted)} measured to explain >= {material:.0%} of the drop")
        return promoted

    def states(self) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]]:
        healthy = evaluate(self.p, *self._apply(lambda c: False))
        broken = evaluate(self.p, *self._apply(lambda c: True))
        return healthy, broken

    # --- writing ---------------------------------------------------------------------------------------

    def write(self, bundle_dir: Path, truth_dir: Path) -> dict[str, object]:
        if bundle_dir.exists():
            shutil.rmtree(bundle_dir)
        bundle_dir.mkdir(parents=True)
        truth_dir.mkdir(parents=True, exist_ok=True)
        healthy, broken = self.states()
        observed = broken[self.p.target]["kpi"] - (self.weekday_dip if self.signal_time.weekday() == 6 else 0.0)
        self._write_signal(bundle_dir, observed)
        if "metrics" not in self.omit:
            self._write_metrics(bundle_dir, healthy, broken, observed)
        if "lineage" not in self.omit:
            _dump_yaml(bundle_dir / "lineage.yaml", {"edges": [{"from": u, "to": d} for u, d in self.p.lineage()]})
        if "changes" not in self.omit:
            self._write_changes(bundle_dir)
        if "logs" not in self.omit:
            self._write_logs(bundle_dir)
        if "runs" not in self.omit:
            self._write_runs(bundle_dir, broken)
        if self.events and "events" not in self.omit:
            _dump_json(
                bundle_dir / "events.json",
                [
                    {
                        "id": e.id,
                        "start": _utc(e.ts),
                        "end": _utc(e.end) if e.end else None,
                        "service": e.service,
                        "component": e.component,
                        "status": e.status,
                        "summary": e.summary,
                        "scope": e.scope,
                    }
                    for e in self.events
                ],
            )
        if self.maintenance:
            _dump_json(bundle_dir / "maintenance.json", self.maintenance)
        if "config" not in self.omit:
            _, cfg_after, _, _ = self._apply(lambda c: True)
            _dump_yaml(
                bundle_dir / "config" / "pipeline.yaml",
                {"pipeline": {"hubs": self.p.hub_codes, **cfg_after}, "regions": self.p.hub_region},
            )
        if "incidents" not in self.omit:
            self._write_past_incidents(bundle_dir)
        self._write_alerts(bundle_dir)
        if self.replayable and any(c.replay_action for c in self.changes):
            self._write_replay(bundle_dir)
        if self.catalog:
            self._write_catalog(bundle_dir)
        for rel, text in self.extra_files.items():
            (bundle_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            (bundle_dir / rel).write_text(text)
        causes = [c for c in self.changes if c.is_cause]
        truth = {
            "incident": self.name,
            "fault_class": self.fault_class,
            "fault_type": self.fault_type,
            "verdict": self.expected_verdict,
            "root_cause_ids": [c.id for c in causes if self.is_visible(c)],
            "root_cause_components": sorted({c.match_component or c.component for c in causes}),
            # One entry per cause. A cause with no record in the bundle (a data shift) is matched by component.
            "causes": [
                {"id": c.id if self.is_visible(c) else None, "component": c.match_component or c.component, "kind": c.kind}
                for c in causes
            ],
            "expected_level": self.expected_level,
            "replayable": self.replayable and any(c.replay_action and c.is_cause for c in self.changes),
            "red_herring_ids": [c.id for c in self.changes if not c.is_cause and self.is_visible(c)],
            "observed_value": round(observed, 4),
            "healthy_value": round(healthy[self.p.target]["kpi"], 4),
            "notes": self.notes,
        }
        if self.answer_key >= 2:  # keys absent from answer key 1, so the first frozen held-out set is reproduced byte for byte
            truth |= {"answer_key": self.answer_key, "measured_shares": self.measured}
        _dump_json(truth_dir / f"{self.name}.json", truth)
        return truth

    def _write_catalog(self, d: Path) -> None:
        r = random.Random(self.p.seed * 31 + 7)
        nodes = sorted({n for e in self.p.lineage() for n in e})
        rows = []
        for n in nodes:
            consumer = n in self.p.consumers
            tier = r.choice(["tier1", "tier2"]) if consumer else ("tier2" if n == self.p.kpi else "tier3")
            rows.append(
                {
                    "component": n,
                    "tier": tier,
                    "customer_facing": consumer and r.random() < 0.5,
                    "sla": r.choice(["99.5% by 09:00 IST", "hourly", "daily 06:00 IST"]) if consumer or n == self.p.kpi else None,
                    "owner": f"team-{n.split('_')[0]}",
                }
            )
        (d / "catalog").mkdir(exist_ok=True)
        _dump_yaml(d / "catalog" / "services.yaml", rows)

    def _write_signal(self, d: Path, observed: float) -> None:
        if self.signal_kind == "job_failure" and self.signal_job:
            sig = {
                "id": f"ALR-{self.hexid(6)}",
                "type": "job_failure",
                "name": f"JobFailed {self.signal_job}",
                "job": self.signal_job,
                "status": "failed",
                "observed_at": _ist(self.signal_time),
                "message": next((r.error for r in self.run_effects if r.job == self.signal_job), "job failed"),
            }
        else:
            sig = {
                "id": f"ALR-{self.hexid(6)}",
                "name": f"{self.p.kpi_metric} below threshold",
                "metric": self.p.kpi_metric,
                "component": self.p.kpi,
                "segment": self.p.target,
                "value": round(observed, 4),
                "threshold": 0.90,
                "condition": "below",
                "observed_at": _ist(self.signal_time),
            }
        _dump_json(d / "signal.json", sig)

    def _series_points(self) -> list[datetime]:
        start = self.signal_time - timedelta(days=28)
        return [start + timedelta(hours=h) for h in range(28 * 24 + 1)]

    def _write_metrics(self, d: Path, healthy: dict, broken: dict, observed: float) -> None:
        noise = {"kpi": 0.006, "rows_landed": 0.025, "delivered_rows": 0.025, "null_ts_rate": 0.002, "delivery_slack_min": 3.0}
        comps = {
            "kpi": self.p.kpi,
            "rows_landed": self.p.landing,
            "delivered_rows": self.p.landing,
            "null_ts_rate": self.p.landing,
            "delivery_slack_min": self.p.deliveries,
        }
        names = {"kpi": self.p.kpi_metric}
        lines = ["ts,metric,component,segment,value"]
        nrng = random.Random(self.rng.random())
        for ts in self._series_points():
            sunday = ts.astimezone(UTC).weekday() == 6
            for hub in self.p.hub_codes:
                state = broken if ts >= self.onset else healthy
                for key, comp in comps.items():
                    base = state[hub][key]
                    if key in ("rows_landed", "delivered_rows"):
                        value = base * (1 + nrng.gauss(0, noise[key])) * (0.9 if sunday else 1.0)
                    elif key == "kpi":
                        value = base + nrng.gauss(0, noise[key]) - (self.weekday_dip if sunday else 0.0)
                        if ts == self.signal_time and hub == self.p.target:
                            value = observed
                        value = min(1.0, max(0.0, value))
                    elif key == "null_ts_rate":
                        value = max(0.0, base + abs(nrng.gauss(0, noise[key])))
                    else:
                        value = base + nrng.gauss(0, noise[key])
                    lines.append(f"{_utc(ts)},{names.get(key, key)},{comp},{hub},{value:.4f}")
        (d / "metrics").mkdir(exist_ok=True)
        (d / "metrics" / "metrics.csv").write_text("\n".join(lines) + "\n")

    def _write_changes(self, d: Path) -> None:
        records = []
        for c in sorted(self.changes, key=lambda x: x.ts):
            if not c.record:
                continue
            rec: dict[str, object] = {
                "id": c.id,
                "ts": _utc(c.ts),
                "kind": c.kind,
                "component": c.component,
                "summary": c.summary,
                "author": c.author,
            }
            if c.scope:
                rec["scope"] = c.scope
            if c.before is not None:
                rec["old_value"], rec["new_value"] = c.before, c.after
            if c.diff:
                path = c.diff_path or f"commits/{c.id}.diff"
                rec["diff_file"] = path
                (d / path).parent.mkdir(parents=True, exist_ok=True)
                (d / path).write_text(c.diff)
            records.append(rec)
        if records:
            _dump_json(d / "changes.json", records)

    def _write_logs(self, d: Path) -> None:
        by_file: dict[str, list[LogSpec]] = {}
        for entry in self.logs:
            by_file.setdefault(entry.file, []).append(entry)
        for file, entries in by_file.items():
            entries.sort(key=lambda e: e.ts)
            out = []
            for e in entries:
                if e.style == "json":
                    out.append(json.dumps({"ts": _utc(e.ts), "level": e.level, "component": e.component, "message": e.message}))
                elif e.style == "ist":
                    out.append(f"{_ist(e.ts)} {e.level} [{e.component}] {e.message}")
                elif e.style == "naive":
                    out.append(f"{e.ts.astimezone(UTC).strftime('%Y-%m-%d %H:%M:%S')} {e.level} {e.component}: {e.message}")
                else:
                    out.append(f"{_utc(e.ts)} {e.level} [{e.component}] {e.message}")
            (d / file).parent.mkdir(parents=True, exist_ok=True)
            (d / file).write_text("\n".join(out) + "\n")

    def _write_runs(self, d: Path, broken: dict) -> None:
        lines = ["job,started_at,ended_at,status,rows,error,segment"]
        start = self.signal_time - timedelta(days=7)
        rr = random.Random(self.rng.random())
        for h in range(7 * 24 + 1):
            ts = start + timedelta(hours=h) - timedelta(minutes=25)
            for hub in self.p.hub_codes:
                job = self.p.ingest_job(hub)
                eff = next((r for r in self.run_effects if r.job == job and ts >= r.start), None)
                rows = int(broken[hub]["rows_landed"] if ts >= self.onset else 440 + rr.randint(-20, 20))
                if eff:
                    lines.append(
                        f'{job},{_utc(ts)},{_utc(ts + timedelta(minutes=rr.randint(2, 9)))},{eff.status},0,"{eff.error}",{hub}'
                    )
                else:
                    lines.append(f"{job},{_utc(ts)},{_utc(ts + timedelta(minutes=rr.randint(3, 6)))},success,{rows},,{hub}")
            for job in (self.p.parser, self.p.kpi):
                t2 = ts + timedelta(minutes=12 if job == self.p.parser else 20)
                lines.append(f"{job},{_utc(t2)},{_utc(t2 + timedelta(minutes=rr.randint(1, 4)))},success,,,")
        (d / "runs").mkdir(exist_ok=True)
        (d / "runs" / "job_runs.csv").write_text("\n".join(lines) + "\n")

    def _write_alerts(self, d: Path) -> None:
        alerts = [
            {
                "alert": "DiskUsageHigh",
                "component": "warehouse_inventory",
                "severity": "warning",
                "fired_at": _utc(self.signal_time - timedelta(minutes=self.rng.randint(20, 90))),
                "message": "disk usage 81%",
            },
        ]
        if self.expected_verdict == "incident":
            alerts.append(
                {
                    "alert": "FreshnessLag",
                    "component": self.p.consumers[0],
                    "severity": "warning",
                    "fired_at": _utc(self.signal_time + timedelta(minutes=self.rng.randint(5, 25))),
                    "message": f"{self.p.consumers[0]} data older than SLA",
                }
            )
        _dump_json(d / "alerts.json", alerts)

    def _write_past_incidents(self, d: Path) -> None:
        _dump_json(
            d / "incidents" / "past_incidents.json",
            [
                {
                    "id": f"INC-{self.rng.randint(1000, 9999)}",
                    "summary": f"{self.p.kpi_metric} dip during partner API throttling",
                    "root_cause": "partner API rate limiting; recovered after quota increase",
                },
                {
                    "id": f"INC-{self.rng.randint(1000, 9999)}",
                    "summary": "billing extract late",
                    "root_cause": "scheduler backlog after region failover",
                },
            ],
        )

    def _write_replay(self, d: Path) -> None:
        r = d / "replay"
        sql_after, cfg_after, feed_after, prom_after = self._apply(lambda c: True)
        (r / "sql").mkdir(parents=True, exist_ok=True)
        (r / "data").mkdir(parents=True, exist_ok=True)
        for name, text in sql_after.items():
            (r / "sql" / name).write_text(text)
        (r / "data" / f"{self.p.feed_table}.csv").write_text(to_csv(feed_after))
        (r / "data" / "promises.csv").write_text(to_csv(prom_after))
        (r / "metric.sql").write_text(metric_query(self.p, self.p.target) + "\n")
        entries = []
        for c in self.changes:
            if not c.replay_action or c.mutation is None:
                continue
            m = c.mutation
            before_state = self._apply(lambda x, cid=c.id: x.id != cid)
            after_state = self._apply(lambda x: True)
            entry: dict[str, object] = {"action": c.replay_action}
            if self.is_visible(c):
                entry["change_id"] = c.id
            else:
                entry["match"] = {"kind": "data", "component": c.match_component}
            if m.kind == "sql":
                (r / "before").mkdir(exist_ok=True)
                (r / "before" / f"{c.id}_{m.target}").write_text(before_state[0][m.target])
                entry.update(target=f"sql/{m.target}", before=f"before/{c.id}_{m.target}", after=f"sql/{m.target}")
            elif m.kind == "config":
                entry.update(target=m.target, before=before_state[1][m.target], after=after_state[1][m.target])
            else:
                table = "promises" if m.target == "promises" else self.p.feed_table
                rows = before_state[3] if m.target == "promises" else before_state[2]
                (r / "before").mkdir(exist_ok=True)
                (r / "before" / f"{c.id}_{table}.csv").write_text(to_csv(rows))
                entry.update(target=table, before=f"before/{c.id}_{table}.csv", after=f"data/{table}.csv")
            entries.append(entry)
        manifest = {
            "pipeline": [f"sql/{n}" for n in PIPELINE],
            "tables": {self.p.feed_table: f"data/{self.p.feed_table}.csv", "promises": "data/promises.csv"},
            "config": cfg_after,
            "metric_query": "metric.sql",
            "changes": entries,
        }
        _dump_yaml(r / "manifest.yaml", manifest)


def _utc(ts: datetime | None) -> str | None:
    return ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else None


def _ist(ts: datetime) -> str:
    return (ts.astimezone(UTC) + IST).strftime("%Y-%m-%dT%H:%M:%S+05:30")


def _dump_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n")


def _dump_yaml(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(obj, sort_keys=False))
