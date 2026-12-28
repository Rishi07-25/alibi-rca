"""The platform itself: its Git repository, its hourly run, its logs and metrics, and the evidence it lets others read."""

from __future__ import annotations

import csv
import io
import json
import math
import os
import random
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import yaml

HUBS = {"JAI": "Jaipur", "LKO": "Lucknow", "NAG": "Nagpur", "VTZ": "Visakhapatnam"}
LOCAL_TIME_HUBS = ("JAI", "VTZ")  # these hubs still send local time; the parser converts it
LOCAL_OFFSET = timedelta(hours=5, minutes=30)
PARCELS = 240  # per hub and hour
HISTORY_DAYS = 15
ALERT_BELOW = 0.88
TOO_EARLY = 260  # minutes before the promise, on average
SETTINGS = {"late_scan_window_min": 60, "grace_min": 30}
# What the jobs accept. A value outside these is a mistake in the file, and the job that reads it stops.
LIMITS = {"late_scan_window_min": (1, 10_080), "grace_min": (-1_440, 1_440)}
STEP_SECONDS = 10.0  # a step or query that runs longer is stopped
STEPS = ("sql/01_load.sql", "sql/02_parse.sql", "sql/03_on_time.sql")
JOBS = dict(zip(STEPS, ("scan_loader", "scan_parser", "on_time_kpi"), strict=True))
TABLES = dict(zip(STEPS, ("scans_landed", "deliveries", "on_time_kpi"), strict=True))  # what each step must leave behind
CONFIG = "config/pipeline.yaml"
METRICS = {
    "on_time_rate": "SELECT on_time_rate FROM on_time_kpi WHERE hub = ?",
    "minutes_before_promise": "SELECT AVG(date_diff('second', d.delivered_utc, CAST(p.promised_utc AS TIMESTAMP))) / 60.0 "
    "FROM promises p JOIN deliveries d USING (parcel_id) WHERE p.hub = ?",
}
LOADER_IDENTITY = "scan-loader@parcels.example"

REPOSITORY = {
    "sql/01_load.sql": """-- Take the partner's scans that arrived inside the late-scan window.
CREATE OR REPLACE TABLE scans_landed AS
SELECT parcel_id, hub, event, clock, scanned_at
FROM partner_scans
WHERE late_by_min <= (SELECT CAST(value AS INTEGER) FROM settings WHERE key = 'late_scan_window_min');
""",
    "sql/02_parse.sql": """-- One row per delivered parcel, with its time in UTC.
CREATE OR REPLACE TABLE deliveries AS
SELECT parcel_id, hub,
       CASE WHEN clock = 'local' THEN TRY_CAST(scanned_at AS TIMESTAMP) - INTERVAL 330 MINUTE
            ELSE TRY_CAST(scanned_at AS TIMESTAMP) END AS delivered_utc
FROM scans_landed
WHERE event = 'DELIVERED';
""",
    "sql/03_on_time.sql": """-- Share of promised parcels that arrived in time, per hub.
CREATE OR REPLACE TABLE on_time_kpi AS
SELECT p.hub,
       AVG(CASE WHEN d.delivered_utc <= CAST(p.promised_utc AS TIMESTAMP)
                     + to_minutes((SELECT CAST(value AS BIGINT) FROM settings WHERE key = 'grace_min'))
                THEN 1.0 ELSE 0.0 END) AS on_time_rate
FROM promises p LEFT JOIN deliveries d USING (parcel_id)
GROUP BY p.hub;
""",
    "config/pipeline.yaml": yaml.safe_dump({"settings": SETTINGS}, sort_keys=False),
    "lineage.yaml": yaml.safe_dump(
        {
            "edges": [
                {"from": u, "to": d}
                for u, d in (
                    ("partner_scans", "scan_loader"),
                    ("scan_loader", "scans_landed"),
                    ("scans_landed", "scan_parser"),
                    ("scan_parser", "deliveries"),
                    ("deliveries", "on_time_kpi"),
                    ("on_time_kpi", "arrival_page"),
                    ("on_time_kpi", "refund_report"),
                )
            ]
        },
        sort_keys=False,
    ),
    "services.yaml": yaml.safe_dump(
        [
            {"component": "on_time_kpi", "tier": "tier1", "customer_facing": False, "sla": "hourly", "owner": "data team"},
            {"component": "arrival_page", "tier": "tier1", "customer_facing": True, "sla": "hourly", "owner": "web team"},
            {"component": "refund_report", "tier": "tier2", "customer_facing": False, "sla": "daily", "owner": "finance"},
        ],
        sort_keys=False,
    ),
    "README.md": "# Parcel pipeline\n\nThree SQL steps, run every hour in order.\n",
}


def utc(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Outside:
    """What is not in our repository: the partner's feed and who may read it."""

    renamed_event_hubs: tuple[str, ...] = ()  # hubs where the partner writes events in a new spelling
    throttled_hub: str | None = None  # loud errors, few lost scans
    loader_can_read: bool = True


@dataclass
class Alert:
    name: str
    body: dict[str, Any]
    evidence: dict[str, bytes]
    raised: datetime
    recovered: datetime | None = None


@dataclass
class Platform:
    folder: Path
    now: datetime
    seed: int = 11
    outside: Outside = field(default_factory=Outside)
    metrics: list[tuple[datetime, str, str, str, float]] = field(default_factory=list)
    logs: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    runs: list[dict[str, Any]] = field(default_factory=list)
    audit: list[dict[str, Any]] = field(default_factory=list)
    partner_news: list[dict[str, Any]] = field(default_factory=list)
    alerts: list[Alert] = field(default_factory=list)
    last_inputs: dict[str, str] = field(default_factory=dict)
    last_good: datetime = field(init=False)
    last_commit: datetime = datetime.min.replace(tzinfo=UTC)
    lock: threading.RLock = field(default_factory=threading.RLock)

    @property
    def repo(self) -> Path:
        return self.folder / "repo"

    @property
    def open_alert(self) -> Alert | None:
        return self.alerts[-1] if self.alerts and self.alerts[-1].recovered is None else None

    # --- the repository ---------------------------------------------------------------------------------------

    def git(self, *args: str, when: datetime | None = None, author: str = "Asha Pillai") -> str:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        stamp = utc(when or self.now)
        env |= {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            # without this, a deleted .git would make git use whatever repository surrounds our folder
            "GIT_CEILING_DIRECTORIES": str(self.folder.resolve()),
            "GIT_AUTHOR_DATE": stamp,
            "GIT_COMMITTER_DATE": stamp,
        }
        mail = f"{author.split()[0].lower()}@parcels.example"
        env |= {"GIT_AUTHOR_NAME": author, "GIT_COMMITTER_NAME": author, "GIT_AUTHOR_EMAIL": mail, "GIT_COMMITTER_EMAIL": mail}
        command = ["git", "-C", str(self.repo), "-c", f"core.hooksPath={os.devnull}", *args]
        try:
            done = subprocess.run(command, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=20)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"git {args[0]}: {type(exc).__name__}") from exc
        if done.returncode:
            raise RuntimeError(f"git {args[0]}: {done.stderr.strip()}")
        return done.stdout

    def commit(self, message: str, files: dict[str, str], author: str = "Asha Pillai", when: datetime | None = None) -> str:
        with self.lock:
            moment = max(when or self.now, self.last_commit + timedelta(minutes=1))
            for path, text in files.items():
                target = (self.repo / path).resolve()
                if not target.is_relative_to(self.repo.resolve()):
                    raise ValueError(f"outside the repository: {path}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
            self.git("add", "-A", *(["-f"] if files else []), "--", *(files or ["."]))
            if self.git("diff", "--cached", "--name-only").strip():  # an edit may have been taken back again
                self.git("commit", "-q", "-m", message, when=moment, author=author)
                self.last_commit = moment
            return self.git("rev-parse", "--short", "HEAD").strip()

    def commit_edits(self) -> None:
        """Whatever a person changed in the working copy goes live with the next run, and into the history."""
        changed = [line[3:].strip('"') for line in self.git("status", "--porcelain").splitlines()]
        if changed:
            self.commit(f"Change by hand: {', '.join(changed)}"[:200], {}, "On-call engineer", self.now + timedelta(minutes=30))

    def healthy_files(self) -> dict[str, str]:
        """The repository's pipeline files as they were before anyone broke them."""
        changed = {path: REPOSITORY[path] for path in (*STEPS, CONFIG) if self._current(path) != REPOSITORY[path]}
        changed |= {
            path: REPOSITORY[path] for path in ("lineage.yaml", "services.yaml") if self._current(path) != REPOSITORY[path]
        }
        if self._current("README.md") is None:
            changed["README.md"] = REPOSITORY["README.md"]
        return changed

    def put_back(self) -> list[str]:
        """Make the pipeline healthy again, whatever was done to the files or to Git. Says what it did."""
        with self.lock:
            try:
                for lock in ("index.lock", "HEAD.lock"):  # left behind by a git command that a person interrupted
                    (self.repo / ".git" / lock).unlink(missing_ok=True)
                files = self.healthy_files()
                # what runs is what is committed, so that has to be healthy too
                files |= {path: REPOSITORY[path] for path in (*STEPS, CONFIG) if self._show("HEAD", path) != REPOSITORY[path]}
                if not files:
                    self.git("status", "--porcelain")
                    return []
                for path in files:
                    self.clear_way(path)
                self.commit("Put the pipeline back", files, "On-call engineer", self.now)
                return [f"{', '.join(files)} back to normal"]
            except (OSError, RuntimeError, ValueError):
                self._new_repository()
                return ["the repository was damaged and has been made again"]

    def _new_repository(self) -> None:
        if self.repo.is_symlink() or self.repo.is_file():
            self.repo.unlink()
        elif self.repo.exists():
            shutil.rmtree(self.repo)
        self.repo.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.commit("Parcel pipeline", REPOSITORY, "On-call engineer", self.now)

    def clear_way(self, path: str) -> None:
        """Remove whatever stands where a file belongs: a link, a folder, or a file in place of its folder."""
        target = self.repo
        parts = Path(path).parts
        for i, part in enumerate(parts, start=1):
            target /= part
            last = i == len(parts)
            if target.is_symlink() or (target.is_file() and (not last or target.stat().st_nlink > 1)):
                target.unlink()
            elif last and target.is_dir():
                shutil.rmtree(target)
            elif last:
                target.unlink(missing_ok=True)

    def read(self, path: str) -> str:
        """A file of the repository. A missing or unreadable one, or a link that leaves the repository, is an OSError."""
        target = self.repo / path
        if not target.resolve().is_relative_to(self.repo.resolve()) or not target.is_file():
            raise FileNotFoundError(f"{path}: file not found")
        try:
            return target.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise OSError(f"{path}: not a UTF-8 text file") from exc

    def _current(self, path: str) -> str | None:
        try:
            return self.read(path)
        except OSError:
            return None

    def _show(self, revision: str, path: str) -> str | None:
        """A file as committed, or None where that revision has no such file."""
        try:
            return self.git("show", f"{revision}:{path}")
        except RuntimeError:
            return None

    def settings(self) -> dict[str, Any]:
        return _settings(self._current(CONFIG))

    def start(self) -> None:
        """A fresh repository and fifteen days of healthy history."""
        shutil.rmtree(self.repo, ignore_errors=True)
        self.repo.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        first = self.now - timedelta(days=HISTORY_DAYS)
        self.commit("Parcel pipeline", REPOSITORY, when=first)
        readme = REPOSITORY["README.md"]
        for days, line, who in ((9, "Owner: data team.", "Asha Pillai"), (2, "Runs at the top of the hour.", "Dev Malhotra")):
            readme += f"\n{line}\n"
            self.commit(f"README: {line.lower().rstrip('.')}", {"README.md": readme}, who, self.now - timedelta(days=days))
        end, hour = self.now, first
        while hour < end:
            hour += timedelta(hours=1)
            self._history(hour)
        self.now = self.last_good = end

    # --- one hour of parcels ----------------------------------------------------------------------------------

    def _parcels(self, hour: datetime) -> list[tuple[str, str, datetime, datetime, int]]:
        """(parcel, hub, promised, delivered, minutes late in the feed). The same hour always gives the same parcels."""
        rng = random.Random(f"{self.seed}-{utc(hour)}")
        out = []
        for hub in HUBS:
            for n in range(PARCELS):
                promised = hour - timedelta(minutes=rng.uniform(0, 60))
                early = rng.gauss(45, 45) if rng.random() < 0.72 else rng.gauss(420, 60)
                row = (f"P{hour:%m%d%H}{hub}{n:03d}", hub, promised, promised - timedelta(minutes=early), rng.randint(0, 9))
                out.append(row)
        return out

    def _history(self, hour: datetime) -> None:
        """A healthy past hour, by the same rules as the SQL but without running it 360 times."""
        parcels = self._parcels(hour)
        for hub in HUBS:
            mine = [p for p in parcels if p[1] == hub]
            margins = [(p[2] - p[3]).total_seconds() / 60 for p in mine]
            self._measure(
                hour, hub, sum(m >= -SETTINGS["grace_min"] for m in margins) / len(mine), len(mine) * 2, sum(margins) / len(mine)
            )
        self._log_healthy(hour, {hub: PARCELS * 2 for hub in HUBS})

    def _measure(self, hour: datetime, hub: str, rate: float | None, landed: int, margin: float | None) -> None:
        if rate is not None:
            self.metrics.append((hour, "on_time_rate", "on_time_kpi", hub, rate))
        self.metrics.append((hour, "scans_landed_rows", "scans_landed", hub, float(landed)))
        if margin is not None:
            self.metrics.append((hour, "minutes_before_promise", "deliveries", hub, margin))

    def log(self, at: datetime, level: str, service: str, message: str) -> None:
        self.logs.setdefault(service, []).append(
            {"timestamp": utc(at), "severity": level, "service": service, "message": message}
        )

    def _run(self, at: datetime, job: str, error: str = "", rows: int | None = None) -> None:
        run = {"job": job, "started_at": utc(at), "status": "failed" if error else "success", "rows": rows, "error": error}
        self.runs.append(run)

    def _log_healthy(self, hour: datetime, landed: dict[str, int]) -> None:
        self._run(hour + timedelta(minutes=1), "scan_loader", rows=sum(landed.values()))
        self.log(hour + timedelta(minutes=1), "INFO", "scan_loader", f"loaded {sum(landed.values())} scans")
        for i, job in enumerate(("scan_parser", "on_time_kpi"), start=2):
            self._run(hour + timedelta(minutes=i), job)
            self.log(hour + timedelta(minutes=i), "INFO", job, "step finished")

    def feed(self, hour: datetime) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """What the partner sends for this hour, and what we promised the customers."""
        scans, promises = [], []
        for i, (pid, hub, promised, delivered, late) in enumerate(self._parcels(hour)):
            clock = "local" if hub in LOCAL_TIME_HUBS else "utc"
            shown = delivered + (LOCAL_OFFSET if clock == "local" else timedelta())
            promises.append({"parcel_id": pid, "hub": hub, "promised_utc": f"{promised:%Y-%m-%d %H:%M:%S}"})
            lost = hub == self.outside.throttled_hub and i % 80 == 7
            word = "Delivered" if hub in self.outside.renamed_event_hubs else "DELIVERED"
            row = {"parcel_id": pid, "hub": hub, "clock": clock, "late_by_min": late}
            scans.append(row | {"event": "PICKUP", "scanned_at": f"{shown - timedelta(hours=5):%Y-%m-%d %H:%M:%S}"})
            if not lost:
                scans.append(row | {"event": word, "scanned_at": f"{shown:%Y-%m-%d %H:%M:%S}"})
        return scans, promises

    def tick(self) -> dict[str, float]:
        """Run the next hour. Returns the on-time rate of each hub, for hubs that got one."""
        with self.lock:
            self.commit_edits()
            self.git("rev-parse", "HEAD")  # without a repository there is nothing to run
            live = {path: self._show("HEAD", path) for path in (*STEPS, CONFIG)}
            self.now += timedelta(hours=1)
            hour = self.now
            scans, promises = self.feed(hour)
            self.last_inputs = {"partner_scans": _csv(scans), "promises": _csv(promises)}
            if self.outside.throttled_hub:
                for i in range(45):
                    text = f"HTTP 429 Too Many Requests hub={self.outside.throttled_hub}, retry {i % 3 + 1} of 3"
                    self.log(hour - timedelta(minutes=50) + timedelta(minutes=i), "ERROR", "partner_scans", text)
            if self.outside.loader_can_read:
                result, failed = self._pipeline(self.last_inputs, live)
            else:
                refused = f"403 Access Denied: table partner_scans, principal {LOADER_IDENTITY} lacks tables.getData"
                result = {hub: {"rate": None, "landed": 0, "margin": None} for hub in HUBS}
                failed = ("scan_loader", refused)
            self._record(hour, result, failed)
            rates = {hub: r["rate"] for hub, r in result.items() if r["rate"] is not None}
            self._watch(hour, rates, failed)
            if hour.hour == 0:
                self._keep_recent()
            return rates

    def _keep_recent(self) -> None:
        """A demo can run for hours. Nobody needs evidence older than three weeks."""
        old = self.now - timedelta(days=21)
        self.metrics = [m for m in self.metrics if m[0] >= old]
        self.runs = [r for r in self.runs if r["started_at"] >= utc(old)]
        for service, rows in self.logs.items():
            self.logs[service] = [r for r in rows if r["timestamp"] >= utc(old)]

    def _pipeline(
        self, tables: dict[str, str], live: dict[str, str | None]
    ) -> tuple[dict[str, dict[str, Any]], tuple[str, str] | None]:
        """The three SQL steps as committed when the hour began. A step that fails stops the ones after it."""
        con = duckdb.connect(":memory:", config={"threads": 1, "memory_limit": "512MB"})
        failed = None
        try:
            with tempfile.TemporaryDirectory(prefix="live-") as tmp:
                for name, text in tables.items():
                    path = Path(tmp) / f"{name}.csv"
                    path.write_text(text, encoding="utf-8")
                    types = "types={'scanned_at': 'VARCHAR'}, " if name == "partner_scans" else ""
                    con.execute(f"CREATE TABLE {name} AS SELECT * FROM read_csv(?, {types}header=true)", [str(path)])
            problem = _config_problem(live[CONFIG])
            con.execute("CREATE TABLE settings (key VARCHAR, value VARCHAR)")
            for key, value in _settings(live[CONFIG]).items():
                con.execute("INSERT INTO settings VALUES (?, ?)", [key, str(value)])
            con.execute("SET enable_external_access = false")
            con.execute("SET lock_configuration = true")
            for step in STEPS:
                if problem and problem[0] == JOBS[step]:
                    failed = (problem[0], f"{CONFIG}: {problem[1]}")
                else:
                    failed = _step(con, step, live[step])
                if failed:
                    break
            with _deadline(con):
                out = {}
                for hub in HUBS:
                    out[hub] = {
                        "rate": _one(con, METRICS["on_time_rate"], hub),
                        "landed": int(_one(con, "SELECT COUNT(*) FROM scans_landed WHERE hub = ?", hub) or 0),
                        "margin": _one(con, METRICS["minutes_before_promise"], hub),
                    }
            if not failed and all(r["rate"] is None for r in out.values()):
                failed = ("on_time_kpi", "on_time_kpi has no on_time_rate for any hub")
            return out, failed
        finally:
            con.close()

    def _record(self, hour: datetime, result: dict[str, dict[str, Any]], failed: tuple[str, str] | None) -> None:
        for hub, r in result.items():
            self._measure(hour, hub, r["rate"], r["landed"], r["margin"])
        done = list(JOBS.values())
        if failed:
            done = done[: done.index(failed[0])]
        for i, job in enumerate(done, start=1):
            self._run(hour + timedelta(minutes=i), job)
            rows = sum(r["landed"] for r in result.values())
            self.log(
                hour + timedelta(minutes=i), "INFO", job, f"loaded {rows} scans" if job == "scan_loader" else "step finished"
            )
        if failed:
            at = hour + timedelta(minutes=4)
            self._run(at, *failed)
            self.log(at, "ERROR", *failed)

    def _without(self, sha: str, path: str) -> str | None:
        """The current file with only this commit taken out, or None when later commits already replaced its lines."""
        with tempfile.TemporaryDirectory(prefix="live-") as tmp:
            target = Path(tmp) / path
            target.parent.mkdir(parents=True)
            current = self._current(path)
            if current is not None:  # undoing a deletion starts from no file
                target.write_text(current, encoding="utf-8")
            diff = self.git("show", "--format=", sha, "--", path)
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {
                "GIT_CEILING_DIRECTORIES": str(Path(tmp).parent)
            }
            done = subprocess.run(
                ["git", "apply", "-R", "-"], cwd=tmp, env=env, input=diff, capture_output=True, text=True, timeout=20
            )
            if done.returncode or not target.is_file():
                return None
            return target.read_text(encoding="utf-8", errors="replace")

    # --- alerting ---------------------------------------------------------------------------------------------

    def _watch(self, hour: datetime, rates: dict[str, float], failed: tuple[str, str] | None) -> None:
        early = {k[3]: k[4] for k in self.metrics[-3 * len(HUBS) :] if k[0] == hour and k[1] == "minutes_before_promise"}
        early = {h: m for h, m in early.items() if m > TOO_EARLY}
        bad = {h: r for h, r in rates.items() if r < ALERT_BELOW}
        if not bad and not early and not failed:
            self.last_good = hour
            if self.open_alert:
                self.open_alert.recovered = hour
            return
        if self.open_alert:
            return
        at = hour + timedelta(minutes=5)
        hub, metric = None, "on_time_rate"
        if failed:
            labels = {"alertname": "PipelineStepFailed", "job": failed[0], "severity": "page"}
            text, value = f"{failed[0]} failed: {failed[1]}", None
        elif bad:
            hub = min(bad, key=lambda h: (bad[h], h))
            labels = {"alertname": "OnTimeRateLow", "service": "on_time_kpi", "hub": hub, "severity": "page"}
            text, value = f"on_time_rate for {hub} is {bad[hub]:.4f}, below {ALERT_BELOW}", bad[hub]
        else:  # numbers can also be too good to be true
            hub, metric = max(early, key=lambda h: (early[h], h)), "minutes_before_promise"
            labels = {"alertname": "DeliveriesTooEarly", "service": "deliveries", "hub": hub, "severity": "page"}
            text, value = f"minutes_before_promise for {hub} is {early[hub]:.4f}, above {TOO_EARLY}", early[hub]
        body = {
            "receiver": "on-call",
            "status": "firing",
            "alerts": [
                {"status": "firing", "labels": labels, "annotations": {"summary": text}, "startsAt": utc(at if failed else hour)}
            ],
        }
        if value is not None:
            body["alerts"][0]["annotations"]["value"] = f"{value:.4f}"
        evidence = self.evidence(hub, metric) | {"alert.json": json.dumps(body, indent=1).encode()}
        self.alerts.append(Alert(f"alert-{at:%d-%H%M}", body, evidence, at))

    # --- evidence ---------------------------------------------------------------------------------------------

    def evidence(self, hub: str | None, metric: str) -> dict[str, bytes]:
        """A frozen copy of what an on-call engineer could read at this moment. Nothing here names the fault."""
        since = self.now - timedelta(days=4)
        files = {
            "git_log.txt": self.git("log", "-p", "--abbrev-commit", "--date=iso-strict", f"--since={utc(since)}"),
            "metrics.csv": _csv(
                [{"ts": utc(t), "metric": m, "component": c, "hub": h, "value": round(v, 4)} for t, m, c, h, v in self.metrics]
            ),
            "job_runs.csv": _csv([r for r in self.runs if r["started_at"] >= utc(self.now - timedelta(days=7))]),
            "lineage.yaml": self._current("lineage.yaml") or "",  # a deleted file is left out, like any empty one
            "services.yaml": self._current("services.yaml") or "",
            CONFIG: self._current(CONFIG) or "",
            "audit_log.json": json.dumps(self.audit, indent=1),
            "partner_changelog.json": json.dumps(self.partner_news, indent=1),
        }
        for service, rows in self.logs.items():
            recent = [r for r in rows if r["timestamp"] >= utc(since)]
            files[f"logs/{service}.jsonl"] = "".join(json.dumps(r) + "\n" for r in recent)
        files |= self._replay_material(METRICS[metric].replace("?", f"'{hub or next(iter(HUBS))}'"))
        return {k: v.encode() for k, v in files.items() if v.strip() not in ("", "[]")}

    def _replay_material(self, metric_sql: str) -> dict[str, str]:
        """The pipeline and this hour's input, so that the hour can be run again somewhere else with one change undone."""
        files = {f"replay/{step}": self._current(step) or "-- file not found\n" for step in STEPS}
        files |= {f"replay/data/{name}.csv": text for name, text in self.last_inputs.items()}
        files["replay/metric.sql"] = f"{metric_sql}\n"
        changes = []
        recent = self.git("log", "--reverse", "--format=%h", f"--since={utc(self.last_good)}").split()
        for sha in recent:  # everything that went live after the last good run
            for path in self.git("diff-tree", "--no-commit-id", "--name-only", "-r", sha).split():
                if path in STEPS:
                    without = self._without(sha, path)
                    if without is None:
                        continue
                    saved = f"before/{sha}_{Path(path).name}"
                    files[f"replay/{saved}"] = without
                    changes.append({"action": "revert_sql", "change_id": sha, "target": path, "before": saved, "after": path})
                elif path == CONFIG:
                    old, new = (_settings(self._show(r, path)) for r in (f"{sha}^", sha))
                    current = self.settings()
                    changes += [
                        {
                            "action": "revert_config",
                            "change_id": sha,
                            "target": k,
                            "before": str(old.get(k)),
                            "after": str(new.get(k)),
                        }
                        for k in new
                        if old.get(k) != new.get(k) and new.get(k) == current.get(k)
                    ]
        manifest = {
            "pipeline": list(STEPS),
            "tables": {name: f"data/{name}.csv" for name in self.last_inputs},
            "config": {k: str(v) for k, v in self.settings().items()},
            "config_table": "settings",
            "metric_query": "metric.sql",
            "changes": changes,
        }
        files["replay/manifest.yaml"] = yaml.safe_dump(manifest, sort_keys=False)
        return files if changes else {}


def _load_settings(text: str | None) -> tuple[dict[str, Any], str | None]:
    """The settings in the file and, when a person's edit broke it as a whole, what is wrong."""
    if text is None:
        return {}, "file not found"
    try:
        found = yaml.safe_load(text)
    except (yaml.YAMLError, ValueError, RecursionError) as exc:
        return {}, f"invalid YAML, {' '.join(str(exc).split())}"[:200]
    settings = found.get("settings") if isinstance(found, dict) else None
    if not isinstance(settings, dict):
        return {}, "no settings found"
    # nested values are dropped: aliases can make a tiny file expand without end
    return {k: v if isinstance(v, str | int | float | None) else type(v).__name__ for k, v in settings.items()}, None


def _settings(text: str | None) -> dict[str, Any]:
    return _load_settings(text)[0]


def _config_problem(text: str | None) -> tuple[str, str] | None:
    """(the job that stops, why), or None when every setting can be used."""
    settings, problem = _load_settings(text)
    if problem:
        return "scan_loader", problem
    for job, key in (("scan_loader", "late_scan_window_min"), ("on_time_kpi", "grace_min")):
        low, high = LIMITS[key]
        if key not in settings:
            return job, f"setting {key} is missing"
        value = settings[key]
        if type(value) is not int:
            return job, f"setting {key} must be a whole number, not {str(value)[:40]!r}"
        if not low <= value <= high:
            return job, f"setting {key} must be from {low} to {high}"
    return None


@contextmanager
def _deadline(con: duckdb.DuckDBPyConnection) -> Iterator[None]:
    """Stop whatever runs on this connection after STEP_SECONDS, so that an edit cannot hang the platform."""
    done = threading.Event()

    def watch() -> None:
        if done.wait(STEP_SECONDS):
            return
        while not done.wait(0.05):  # again and again: a later query must not start an endless run either
            con.interrupt()

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        yield
    finally:
        done.set()
        watcher.join()


def _step(con: duckdb.DuckDBPyConnection, step: str, sql: str | None) -> tuple[str, str] | None:
    """Run one SQL file. Returns (job, error) when it fails."""
    if sql is None:
        return JOBS[step], f"{step}: file not found"
    try:
        with _deadline(con):
            con.execute(sql)
            made = con.execute("SELECT COUNT(*) FROM information_schema.tables WHERE lower(table_name) = ?", [TABLES[step]])
            if not made.fetchone()[0]:
                return JOBS[step], f"{step} did not create the table {TABLES[step]}"
    except duckdb.InterruptException:
        return JOBS[step], f"{step} ran longer than {STEP_SECONDS:g} seconds and was stopped"
    except Exception as exc:  # whatever a hand-written statement raises, it is this job that failed
        return JOBS[step], " ".join(str(exc).split("\n")[0].split())[:300]
    return None


def _one(con: duckdb.DuckDBPyConnection, sql: str, hub: str) -> float | None:
    try:
        row = con.execute(sql, [hub]).fetchone()
        value = float(row[0]) if row and row[0] is not None else None
    except (duckdb.Error, TypeError, ValueError, OverflowError):  # no such table, or not a number
        return None
    return value if value is not None and math.isfinite(value) else None


def _csv(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return ""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()
