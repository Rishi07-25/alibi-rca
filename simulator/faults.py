"""Fault injector: true faults and red herrings for the simulated platform.

Each function adds changes, logs, runs and events to an Incident. A fault marks its change ``is_cause``.
These are generator internals; the agent never sees this module or the ground truth it produces.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

from simulator.incident import ChangeSpec, EventSpec, Incident, Mutation, Rows, RunEffect


def _only(hubs: list[str], fn: Callable[[dict[str, str]], dict[str, str] | None]) -> Callable[[Rows], Rows]:
    def apply(rows: Rows) -> Rows:
        out: Rows = []
        for r in rows:
            if r["hub"] in hubs:
                new = fn(dict(r))
                if new is not None:
                    out.append(new)
            else:
                out.append(r)
        return out

    return apply


def _stable_drop(inc: Incident, share: float, hubs: list[str], event: str = "DELIVERED") -> Callable[[Rows], Rows]:
    """Deterministic drop by parcel number, independent of Python hash randomisation."""
    offset = inc.rng.randint(0, 99)

    def fn(r: dict[str, str]) -> dict[str, str] | None:
        if r["event"] != event:
            return r
        n = int(r["parcel_id"].split("-")[1])
        return None if ((n * 37 + offset) % 100) < share * 100 else r

    return _only(hubs, fn)


def _when(inc: Incident, minutes_before_onset: tuple[int, int]) -> object:
    return inc.onset - timedelta(minutes=inc.rng.randint(*minutes_before_onset))


# ---------------------------------------------------------------------------------------------------------
# Background: normal operational logs, present in every incident
# ---------------------------------------------------------------------------------------------------------


def background(inc: Incident) -> None:
    p = inc.p
    start = inc.signal_time - timedelta(hours=30)
    for h in range(31):
        ts = start + timedelta(hours=h)
        for hub in p.hub_codes:
            inc.log(
                "logs/ingest.log",
                ts - timedelta(minutes=24),
                "INFO",
                p.ingest_job(hub),
                f"loaded batch rows={430 + inc.rng.randint(-25, 25)} window={p.config['batch_window_minutes']}m",
                "ist",
            )
        inc.log(
            "logs/parser.log",
            ts - timedelta(minutes=12),
            "INFO",
            p.parser,
            f"parsed {inc.rng.randint(800, 900)} records",
            "naive",
        )
        inc.log("logs/kpi.log", ts - timedelta(minutes=5), "INFO", p.kpi, "kpi refresh complete", "json")
        if h % 6 == 0:
            inc.log(
                "logs/api_client.log",
                ts - timedelta(minutes=30),
                "WARN",
                p.api,
                "HTTP 503 Service Unavailable (retry 1/3) - retry succeeded",
                "utc",
            )


# ---------------------------------------------------------------------------------------------------------
# Red herrings
# ---------------------------------------------------------------------------------------------------------


def herring_batch_window(inc: Incident) -> None:
    p = inc.p
    new = str(inc.rng.choice([30, 45, 90]))
    inc.changes.append(
        ChangeSpec(
            id=f"CFG-{inc.rng.randint(1000, 9999)}",
            ts=_when(inc, (40, 300)),
            kind="config",
            component=p.ingest,
            summary=f"ingestion batch window changed from 60 to {new} minutes",
            author=inc.author(),
            before="60",
            after=new,
            mutation=Mutation("config", "batch_window_minutes", value=new),
            replay_action="revert_config",
        )
    )


def herring_api_throttle(inc: Incident, share: float = 0.04) -> None:
    """Loud but minor: partner API starts rate limiting; most calls succeed on retry."""
    p = inc.p
    start = _when(inc, (10, 60))
    eid = f"EVT-{inc.rng.randint(100, 999)}"
    inc.events.append(
        EventSpec(
            eid,
            start,
            None,
            f"{p.partner} partner API",
            p.api,
            "degraded",
            f"{p.partner} enforcing new per-client rate limits",
            [p.target],
        )
    )
    for i in range(inc.rng.randint(120, 200)):
        ts = start + timedelta(seconds=i * inc.rng.randint(20, 50))
        if ts > inc.signal_time:
            break
        inc.log(
            "logs/api_client.log",
            ts,
            "ERROR",
            p.api,
            f"HTTP 429 Too Many Requests for hub={p.target} (retry {i % 3 + 1}/3)",
            "utc",
        )
    inc.changes.append(
        ChangeSpec(
            id=eid,
            ts=start,
            kind="dependency",
            component=p.api,
            summary="partner API rate limiting",
            author="",
            mutation=Mutation("table", "feed", rows=_stable_drop(inc, share, [p.target])),
            replay_action="replace_partition",
            record=False,
        )
    )


def herring_consumer_deploy(inc: Incident) -> None:
    p = inc.p
    c = p.consumers[-1]
    inc.changes.append(
        ChangeSpec(
            id=f"DEP-{inc.rng.randint(1000, 9999)}",
            ts=_when(inc, (20, 200)),
            kind="deploy",
            component=c,
            summary=f"deploy {c} v{inc.rng.randint(2, 9)}.{inc.rng.randint(0, 20)}.0",
            author=inc.author(),
        )
    )
    inc.log("logs/deploy.log", inc.changes[-1].ts, "INFO", "deployer", f"deployed {c} ({inc.changes[-1].id})", "json")


def herring_inventory_commit(inc: Incident) -> None:
    sha = inc.hexid()
    diff = (
        "diff --git a/inventory/report.py b/inventory/report.py\n--- a/inventory/report.py\n+++ b/inventory/report.py\n"
        "@@ -10,7 +10,7 @@ def build_report(rows):\n-    rows = sorted(rows, key=lambda r: r.sku)\n+    rows = sorted(rows, key=lambda r: (r.sku, r.bin))\n"
    )
    inc.changes.append(
        ChangeSpec(
            id=sha,
            ts=_when(inc, (30, 600)),
            kind="commit",
            component="warehouse_inventory",
            summary="inventory report: stable sort by bin",
            author=inc.author(),
            diff=diff,
        )
    )


def herring_after_onset(inc: Incident) -> None:
    p = inc.p
    inc.changes.append(
        ChangeSpec(
            id=f"CFG-{inc.rng.randint(1000, 9999)}",
            ts=inc.onset + timedelta(minutes=inc.rng.randint(15, 40)),
            kind="config",
            component=p.parser,
            summary="parser log level DEBUG -> INFO",
            author=inc.author(),
            before="DEBUG",
            after="INFO",
        )
    )


HERRINGS: dict[str, Callable[[Incident], None]] = {
    "batch_window": herring_batch_window,
    "api_throttle": herring_api_throttle,
    "consumer_deploy": herring_consumer_deploy,
    "inventory_commit": herring_inventory_commit,
    "after_onset": herring_after_onset,
}


# ---------------------------------------------------------------------------------------------------------
# True faults. Each returns nothing and marks its change(s) is_cause=True.
# ---------------------------------------------------------------------------------------------------------


def fault_tz_drop(inc: Incident) -> None:
    """Application code defect: parser stops converting the legacy local-time format to UTC. No errors."""
    p = inc.p
    sha = inc.hexid()
    diff = (
        f"diff --git a/{p.parser}/timeparse.py b/{p.parser}/timeparse.py\n--- a/{p.parser}/timeparse.py\n"
        f"+++ b/{p.parser}/timeparse.py\n@@ -21,9 +21,6 @@ def to_utc(ts, fmt):\n"
        '-    if fmt == "v1":\n-        # legacy partner feeds send local time\n-        return ts - LOCAL_OFFSET\n'
        "     return ts\n"
    )
    inc.changes.append(
        ChangeSpec(
            id=sha,
            ts=_when(inc, (5, 30)),
            kind="commit",
            component=p.parser,
            summary="refactor: simplify timestamp handling in parser",
            author=inc.author(),
            scope=list(p.v1_hubs),
            diff=diff,
            mutation=Mutation("sql", "parse.sql", sql=lambda s: s.replace(" - INTERVAL 330 MINUTE", "")),
            replay_action="revert_sql",
            is_cause=True,
        )
    )
    inc.fault_class = "app_code"


def fault_schema_enum(inc: Incident) -> None:
    p = inc.p
    cid = f"SCH-{inc.rng.randint(100, 999)}"

    def fn(r: dict[str, str]) -> dict[str, str]:
        r["event"] = r["event"].title()
        return r

    inc.changes.append(
        ChangeSpec(
            id=cid,
            ts=_when(inc, (5, 40)),
            kind="schema",
            component=p.api,
            summary=f"{p.partner} data contract v3: event codes now title case",
            author=f"integrations@{p.partner}.example",
            scope=[p.target],
            mutation=Mutation("table", "feed", rows=_only([p.target], fn)),
            replay_action="restore_schema",
            is_cause=True,
        )
    )
    inc.fault_class = "schema"


def fault_schema_ts_format(inc: Incident) -> None:
    p = inc.p
    cid = f"SCH-{inc.rng.randint(100, 999)}"

    def fn(r: dict[str, str]) -> dict[str, str]:
        y, mo, rest = r["scan_ts_local"][:4], r["scan_ts_local"][5:7], r["scan_ts_local"][8:]
        r["scan_ts_local"] = f"{rest[:2]}/{mo}/{y} {rest[3:]}"
        return r

    inc.changes.append(
        ChangeSpec(
            id=cid,
            ts=_when(inc, (5, 40)),
            kind="schema",
            component=p.api,
            summary=f"{p.partner} contract v4: scan timestamp format aligned to regional standard",
            author=f"integrations@{p.partner}.example",
            scope=[p.target],
            mutation=Mutation("table", "feed", rows=_only([p.target], fn)),
            replay_action="restore_schema",
            is_cause=True,
        )
    )
    inc.fault_class = "schema"


def fault_sql_grace_sign(inc: Incident) -> None:
    p = inc.p
    sha = inc.hexid()
    diff = (
        "diff --git a/sql/kpi.sql b/sql/kpi.sql\n--- a/sql/kpi.sql\n+++ b/sql/kpi.sql\n@@ -3,4 +3,4 @@\n"
        "-                 AND d.delivered_utc <= CAST(pr.promised_by_utc AS TIMESTAMP)\n-                     + to_minutes(grace)\n"
        "+                 AND d.delivered_utc <= CAST(pr.promised_by_utc AS TIMESTAMP)\n+                     - to_minutes(grace)\n"
    )
    inc.changes.append(
        ChangeSpec(
            id=sha,
            ts=_when(inc, (5, 40)),
            kind="commit",
            component=p.kpi,
            summary="kpi: align grace handling with SLA doc",
            author=inc.author(),
            diff=diff,
            mutation=Mutation("sql", "kpi.sql", sql=lambda s: s.replace("+ to_minutes(", "- to_minutes(")),
            replay_action="revert_sql",
            is_cause=True,
        )
    )
    inc.fault_class = "sql"


def fault_sql_interval_unit(inc: Incident) -> None:
    p = inc.p
    sha = inc.hexid()
    diff = (
        "diff --git a/sql/kpi.sql b/sql/kpi.sql\n--- a/sql/kpi.sql\n+++ b/sql/kpi.sql\n@@ -4,1 +4,1 @@\n"
        "-                     + to_minutes(grace)\n+                     + to_seconds(grace)\n"
    )
    inc.changes.append(
        ChangeSpec(
            id=sha,
            ts=_when(inc, (5, 40)),
            kind="commit",
            component=p.kpi,
            summary="kpi: use second precision for comparisons",
            author=inc.author(),
            diff=diff,
            mutation=Mutation("sql", "kpi.sql", sql=lambda s: s.replace("+ to_minutes(", "+ to_seconds(")),
            replay_action="revert_sql",
            is_cause=True,
        )
    )
    inc.fault_class = "sql"


def fault_config_window(inc: Incident) -> None:
    p = inc.p
    inc.changes.append(
        ChangeSpec(
            id=f"CFG-{inc.rng.randint(1000, 9999)}",
            ts=_when(inc, (5, 40)),
            kind="config",
            component=p.ingest,
            summary="ingestion batch window changed from 60 to 4 minutes",
            author=inc.author(),
            before="60",
            after="4",
            mutation=Mutation("config", "batch_window_minutes", value="4"),
            replay_action="revert_config",
            is_cause=True,
        )
    )
    inc.fault_class = "infra_config"


def fault_config_grace(inc: Incident) -> None:
    p = inc.p
    inc.changes.append(
        ChangeSpec(
            id=f"CFG-{inc.rng.randint(1000, 9999)}",
            ts=_when(inc, (5, 40)),
            kind="config",
            component=p.kpi,
            summary="grace_minutes changed from 30 to 0",
            author=inc.author(),
            before="30",
            after="0",
            mutation=Mutation("config", "grace_minutes", value="0"),
            replay_action="revert_config",
            is_cause=True,
        )
    )
    inc.fault_class = "infra_config"


def fault_infra_oom(inc: Incident) -> None:
    p = inc.p
    job = p.ingest_job(p.target)
    cid = f"INF-{inc.rng.randint(1000, 9999)}"
    inc.changes.append(
        ChangeSpec(
            id=cid,
            ts=_when(inc, (10, 40)),
            kind="infra",
            component=p.ingest,
            summary=f"worker memory for {job} reduced 4Gi -> 512Mi",
            author=inc.author(),
            scope=[p.target],
            before="4Gi",
            after="512Mi",
            mutation=Mutation("table", "feed", rows=_only([p.target], lambda r: None)),
            is_cause=True,
        )
    )
    inc.run_effects.append(RunEffect(job, inc.onset, "failed", "Container killed: OOMKilled (exit 137)"))
    for i in range(3):
        inc.log(
            "logs/ingest.log",
            inc.onset + timedelta(minutes=35 + 60 * i),
            "ERROR",
            job,
            "worker exited with code 137 (OOMKilled)",
            "ist",
        )
    inc.replayable = False
    inc.fault_class = "infra_config"


def fault_api_throttle_major(inc: Incident) -> None:
    herring_api_throttle(inc, share=0.45)
    inc.changes[-1].is_cause = True
    inc.changes[-1].summary = "partner API rate limiting (heavy)"
    inc.fault_class = "api_dependency"


def fault_dq_null_ts(inc: Incident) -> None:
    p = inc.p
    off = inc.rng.randint(0, 99)

    def fn(r: dict[str, str]) -> dict[str, str]:
        n = int(r["parcel_id"].split("-")[1])
        if r["event"] == "DELIVERED" and (n * 53 + off) % 100 < 38:
            r["scan_ts_local"] = ""
        return r

    inc.changes.append(
        ChangeSpec(
            id="data-shift",
            ts=inc.onset,
            kind="data",
            component=p.landing,
            summary="source sends empty scan timestamps",
            author="",
            mutation=Mutation("table", "feed", rows=_only([p.target], fn)),
            replay_action="replace_partition",
            is_cause=True,
            record=False,
            match_component=p.landing,
        )
    )
    inc.fault_class = "data_quality"


def fault_dq_mislabel(inc: Incident) -> None:
    p = inc.p
    off = inc.rng.randint(0, 99)

    def fn(r: dict[str, str]) -> dict[str, str]:
        n = int(r["parcel_id"].split("-")[1])
        if r["event"] == "DELIVERED" and (n * 29 + off) % 100 < 33:
            r["event"] = "PICKUP"
        return r

    inc.changes.append(
        ChangeSpec(
            id="data-shift",
            ts=inc.onset,
            kind="data",
            component=p.landing,
            summary="source mislabels delivery scans",
            author="",
            mutation=Mutation("table", "feed", rows=_only([p.target], fn)),
            replay_action="replace_partition",
            is_cause=True,
            record=False,
            match_component=p.landing,
        )
    )
    inc.fault_class = "data_quality"


def fault_pipeline_partial(inc: Incident) -> None:
    p = inc.p
    cid = f"SCH-DAG-{inc.rng.randint(100, 999)}"
    inc.changes.append(
        ChangeSpec(
            id=cid,
            ts=_when(inc, (5, 40)),
            kind="config",
            component=p.ingest,
            summary=f"scheduler: {p.parser} no longer waits for {p.ingest_job(p.target)} completion",
            author=inc.author(),
            scope=[p.target],
            mutation=Mutation("table", "feed", rows=_stable_drop(inc, 0.55, [p.target])),
            replay_action="replace_partition",
            is_cause=True,
        )
    )
    for i in range(3):
        inc.log(
            "logs/parser.log",
            inc.onset + timedelta(minutes=12 + 60 * i),
            "WARN",
            p.parser,
            f"input partition for hub {p.target} not finalised at start; continuing",
            "naive",
        )
    inc.fault_class = "pipeline"


def fault_pipeline_skip(inc: Incident) -> None:
    p = inc.p
    job = p.ingest_job(p.target)
    cid = f"SCH-DAG-{inc.rng.randint(100, 999)}"
    inc.changes.append(
        ChangeSpec(
            id=cid,
            ts=_when(inc, (10, 40)),
            kind="config",
            component=p.ingest,
            summary=f"scheduler: {job} sensor timeout lowered to 1m",
            author=inc.author(),
            scope=[p.target],
            mutation=Mutation("table", "feed", rows=_only([p.target], lambda r: None)),
            is_cause=True,
        )
    )
    inc.run_effects.append(RunEffect(job, inc.onset, "skipped", "upstream sensor timed out; run skipped"))
    inc.replayable = False
    inc.fault_class = "pipeline"


def fault_gcp_degraded(inc: Incident) -> None:
    p = inc.p
    region = p.hub_region[p.target]
    hubs = [h for h in p.hub_codes if p.hub_region[h] == region]
    eid = f"GCP-{inc.rng.randint(10000, 99999)}"
    inc.events.append(
        EventSpec(
            eid,
            _when(inc, (5, 20)),
            None,
            "Google Cloud BigQuery",
            p.ingest,
            "degraded",
            f"Elevated error rates for streaming inserts in {region}",
            hubs,
        )
    )
    inc.changes.append(
        ChangeSpec(
            id=eid,
            ts=inc.events[-1].ts,
            kind="external",
            component=p.ingest,
            summary="cloud warehouse degradation",
            author="",
            scope=hubs,
            mutation=Mutation("table", "feed", rows=_only(hubs, lambda r: None)),
            is_cause=True,
            record=False,
        )
    )
    for hub in hubs:
        inc.run_effects.append(
            RunEffect(p.ingest_job(hub), inc.onset, "failed", "DEADLINE_EXCEEDED: insertAll timed out after 600s")
        )
    inc.replayable = False
    inc.fault_class = "gcp"


def fault_auth_iam(inc: Incident) -> None:
    p = inc.p
    job = p.ingest_job(p.target)
    cid = f"IAM-{inc.rng.randint(1000, 9999)}"
    inc.changes.append(
        ChangeSpec(
            id=cid,
            ts=_when(inc, (10, 40)),
            kind="permission",
            component=p.ingest,
            summary=f"remove roles/bigquery.dataEditor from sa-{job}",
            author=inc.author(),
            scope=[p.target],
            mutation=Mutation("table", "feed", rows=_only([p.target], lambda r: None)),
            is_cause=True,
        )
    )
    inc.run_effects.append(
        RunEffect(job, inc.onset, "failed", f"403 PERMISSION_DENIED: sa-{job} lacks bigquery.tables.updateData")
    )
    for i in range(3):
        inc.log(
            "logs/ingest.log",
            inc.onset + timedelta(minutes=35 + 60 * i),
            "ERROR",
            job,
            "403 PERMISSION_DENIED on load job",
            "ist",
        )
    inc.replayable = False
    inc.signal_kind, inc.signal_job = "job_failure", job
    inc.fault_class = "auth"


def fault_auth_key_rotation(inc: Incident) -> None:
    p = inc.p
    job = p.ingest_job(p.target)
    cid = f"SEC-{inc.rng.randint(1000, 9999)}"
    inc.changes.append(
        ChangeSpec(
            id=cid,
            ts=_when(inc, (10, 40)),
            kind="permission",
            component=p.api,
            summary=f"rotated partner API credential for {job}; old key revoked",
            author=inc.author(),
            scope=[p.target],
            mutation=Mutation("table", "feed", rows=_only([p.target], lambda r: None)),
            is_cause=True,
        )
    )
    inc.run_effects.append(RunEffect(job, inc.onset, "failed", "401 Unauthorized: invalid API credential"))
    inc.replayable = False
    inc.signal_kind, inc.signal_job = "job_failure", job
    inc.fault_class = "auth"


def fault_promise_rule(inc: Incident) -> None:
    """Unseen class: upstream business rule change in the promise service. No playbook covers it."""
    from datetime import datetime

    def fn(rows: Rows) -> Rows:
        out = []
        for r in rows:
            r = dict(r)
            t = datetime.strptime(r["promised_by_utc"], "%Y-%m-%d %H:%M:%S") - timedelta(minutes=100)
            r["promised_by_utc"] = t.strftime("%Y-%m-%d %H:%M:%S")
            out.append(r)
        return out

    inc.changes.append(
        ChangeSpec(
            id=f"BR-{inc.rng.randint(100, 999)}",
            ts=_when(inc, (5, 40)),
            kind="business_rule",
            component="promise_service",
            summary="promise service: new cut-off rule for same-day promises",
            author=inc.author(),
            mutation=Mutation("table", "promises", rows=fn),
            replay_action="replace_partition",
            is_cause=True,
        )
    )
    inc.fault_class = "unseen_business_rule"


def _contract_change(inc: Incident, summary: str, fn: Callable[[dict[str, str]], dict[str, str]]) -> None:
    p = inc.p
    inc.changes.append(
        ChangeSpec(
            id=f"SCH-{inc.rng.randint(100, 999)}",
            ts=_when(inc, (5, 40)),
            kind="schema",
            component=p.api,
            summary=f"{p.partner} {summary}",
            author=f"integrations@{p.partner}.example",
            scope=[p.target],
            mutation=Mutation("table", "feed", rows=_only([p.target], fn)),
            replay_action="restore_schema",
            is_cause=True,
        )
    )
    inc.fault_class = "schema"


def fault_schema_codes_padded(inc: Incident) -> None:
    """The partner moves to a fixed-width export, so event codes arrive with spaces around them."""

    def fn(r: dict[str, str]) -> dict[str, str]:
        r["event"] = f"{r['event']:<12}"
        return r

    _contract_change(inc, "contract v5: fixed-width export", fn)


def fault_schema_ts_epoch(inc: Incident) -> None:
    """Scan times arrive as seconds since 1970 instead of text."""
    from datetime import UTC, datetime

    def fn(r: dict[str, str]) -> dict[str, str]:
        t = datetime.strptime(r["scan_ts_local"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
        r["scan_ts_local"] = str(int(t.timestamp()))
        return r

    _contract_change(inc, "contract v5: scan times as numbers", fn)


def fault_schema_codes_numeric(inc: Incident) -> None:
    """Event codes become numbers. The evidence holds no mapping, so only the partner can say what they mean."""
    codes = {"PICKUP": "10", "DELIVERED": "40"}

    def fn(r: dict[str, str]) -> dict[str, str]:
        r["event"] = codes.get(r["event"], r["event"])
        return r

    _contract_change(inc, "contract v6: compact event codes", fn)


def fault_sql_extra_filter(inc: Incident) -> None:
    """A clean-up commit adds a filter that silently drops the older feed format."""
    p = inc.p
    sha = inc.hexid()
    diff = (
        "diff --git a/sql/parse.sql b/sql/parse.sql\n--- a/sql/parse.sql\n+++ b/sql/parse.sql\n@@ -6,1 +6,2 @@\n"
        "-WHERE event = 'DELIVERED';\n+WHERE event = 'DELIVERED'\n+  AND fmt <> 'v1';\n"
    )
    inc.changes.append(
        ChangeSpec(
            id=sha,
            ts=_when(inc, (5, 40)),
            kind="commit",
            component=p.deliveries,
            summary="deliveries: skip retired feed format",
            author=inc.author(),
            scope=list(p.v1_hubs),
            diff=diff,
            mutation=Mutation(
                "sql",
                "parse.sql",
                sql=lambda s: s.replace("WHERE event = 'DELIVERED';", "WHERE event = 'DELIVERED'\n  AND fmt <> 'v1';"),
            ),
            replay_action="revert_sql",
            is_cause=True,
        )
    )
    inc.fault_class = "sql"


FAULTS: dict[str, Callable[[Incident], None]] = {
    "tz_drop": fault_tz_drop,
    "schema_enum": fault_schema_enum,
    "schema_ts_format": fault_schema_ts_format,
    "sql_grace_sign": fault_sql_grace_sign,
    "sql_interval_unit": fault_sql_interval_unit,
    "config_window": fault_config_window,
    "config_grace": fault_config_grace,
    "infra_oom": fault_infra_oom,
    "api_throttle_major": fault_api_throttle_major,
    "dq_null_ts": fault_dq_null_ts,
    "dq_mislabel": fault_dq_mislabel,
    "pipeline_partial": fault_pipeline_partial,
    "pipeline_skip": fault_pipeline_skip,
    "gcp_degraded": fault_gcp_degraded,
    "auth_iam": fault_auth_iam,
    "auth_key_rotation": fault_auth_key_rotation,
    "promise_rule": fault_promise_rule,
    "schema_codes_padded": fault_schema_codes_padded,
    "schema_ts_epoch": fault_schema_ts_epoch,
    "schema_codes_numeric": fault_schema_codes_numeric,
    "sql_extra_filter": fault_sql_extra_filter,
}
