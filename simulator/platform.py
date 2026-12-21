"""A simulated parcel-tracking platform: names, topology, pipeline SQL and snapshot data, all seeded.

scanner feed (partner API) -> ingestion job -> landing table -> parser -> delivery table -> on-time KPI -> consumers
promise service -> promises table -> on-time KPI
"""

from __future__ import annotations

import csv
import io
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from alibi.config import ReplayConfig
from alibi.replay.sandbox import ReplayState, run_queries

CITIES = [
    ("CHN", "Chennai"),
    ("MUM", "Mumbai"),
    ("DEL", "Delhi"),
    ("BLR", "Bengaluru"),
    ("HYD", "Hyderabad"),
    ("KOL", "Kolkata"),
    ("PNQ", "Pune"),
    ("AMD", "Ahmedabad"),
]
PARTNERS = ["swiftscan", "parcelpoint", "trackwell", "scanlink", "routeiq", "dockhand"]
LANDING = ["raw_scans", "landing_scan_events", "scan_landing", "scans_landing"]
PARSER = ["scan_parser", "event_normalizer", "parse_scans", "scan_normaliser"]
DELIVERIES = ["deliveries", "delivery_events", "fact_deliveries"]
KPI = ["ontime_kpi", "kpi_on_time", "otd_kpi"]
KPI_METRIC = ["on_time_rate", "otd_rate", "on_time_share"]
CONSUMERS = ["eta_dashboard", "billing_extract", "sla_report", "customer_notifications", "ops_weekly"]
REGIONS = ["asia-south1", "asia-south2"]
IST = timedelta(hours=5, minutes=30)


@dataclass
class Platform:
    seed: int
    hubs: list[tuple[str, str]]
    target: str
    hub_region: dict[str, str]
    v1_hubs: list[str]
    partner: str
    api: str
    ingest: str
    landing: str
    parser: str
    deliveries: str
    kpi: str
    kpi_metric: str
    consumers: list[str]
    feed_table: str
    config: dict[str, str] = field(default_factory=dict)

    @property
    def hub_codes(self) -> list[str]:
        return [h for h, _ in self.hubs]

    def city(self, code: str) -> str:
        return dict(self.hubs)[code]

    def ingest_job(self, hub: str) -> str:
        return f"{self.ingest}_{hub.lower()}"

    def lineage(self) -> list[tuple[str, str]]:
        edges = [
            (self.api, self.ingest),
            (self.ingest, self.landing),
            (self.landing, self.parser),
            (self.parser, self.deliveries),
            (self.deliveries, self.kpi),
            ("promise_service", "promises"),
            ("promises", self.kpi),
            ("warehouse_inventory", "inventory_report"),
        ]
        edges += [(self.kpi, c) for c in self.consumers]
        return edges


def make_platform(rng: random.Random) -> Platform:
    hubs = rng.sample(CITIES, 4)
    target = hubs[0][0]
    partner = rng.choice(PARTNERS)
    v1 = [target] + ([hubs[1][0]] if rng.random() < 0.4 else [])
    regions = {h: REGIONS[0] if i < 2 else REGIONS[1] for i, (h, _) in enumerate(hubs)}
    return Platform(
        seed=0,
        hubs=hubs,
        target=target,
        hub_region=regions,
        v1_hubs=v1,
        partner=partner,
        api=f"{partner}_api",
        ingest=f"ingest_{partner}",
        landing=rng.choice(LANDING),
        parser=rng.choice(PARSER),
        deliveries=rng.choice(DELIVERIES),
        kpi=rng.choice(KPI),
        kpi_metric=rng.choice(KPI_METRIC),
        consumers=rng.sample(CONSUMERS, rng.randint(2, 3)),
        feed_table=f"{partner}_feed",
        config={"batch_window_minutes": "60", "grace_minutes": "30"},
    )


def pipeline_sql(p: Platform) -> dict[str, str]:
    """Healthy versions of the three pipeline steps."""
    return {
        "ingest.sql": (
            f"CREATE OR REPLACE TABLE {p.landing} AS\n"
            f"SELECT parcel_id, hub, event, fmt, scan_ts_local\n"
            f"FROM {p.feed_table}\n"
            f"WHERE ingest_lag_min <= (SELECT CAST(value AS INTEGER) FROM alibi_config WHERE key = 'batch_window_minutes');\n"
        ),
        "parse.sql": (
            f"CREATE OR REPLACE TABLE {p.deliveries} AS\n"
            f"SELECT parcel_id, hub,\n"
            f"       CASE WHEN fmt = 'v1' THEN TRY_CAST(scan_ts_local AS TIMESTAMP) - INTERVAL 330 MINUTE\n"
            f"            ELSE TRY_CAST(scan_ts_local AS TIMESTAMP) END AS delivered_utc\n"
            f"FROM {p.landing}\n"
            f"WHERE event = 'DELIVERED';\n"
        ),
        "kpi.sql": (
            f"CREATE OR REPLACE TABLE {p.kpi} AS\n"
            f"SELECT pr.hub,\n"
            f"       AVG(CASE WHEN d.delivered_utc IS NOT NULL\n"
            f"                 AND d.delivered_utc <= CAST(pr.promised_by_utc AS TIMESTAMP)\n"
            f"                     + to_minutes((SELECT CAST(value AS BIGINT) FROM alibi_config WHERE key = 'grace_minutes'))\n"
            f"                THEN 1.0 ELSE 0.0 END) AS {p.kpi_metric}\n"
            f"FROM promises pr LEFT JOIN {p.deliveries} d USING (parcel_id)\n"
            f"GROUP BY pr.hub;\n"
        ),
    }


PIPELINE = ("ingest.sql", "parse.sql", "kpi.sql")


def metric_query(p: Platform, hub: str) -> str:
    return f"SELECT {p.kpi_metric} AS value FROM {p.kpi} WHERE hub = '{hub}'"


def component_queries(p: Platform, hub: str) -> dict[str, str]:
    """Per-hub health metrics for each component's output."""
    return {
        "kpi": metric_query(p, hub),
        "rows_landed": f"SELECT COUNT(*) FROM {p.landing} WHERE hub = '{hub}'",
        "delivery_slack_min": (
            f"SELECT COALESCE(AVG(date_diff('minute', d.delivered_utc, CAST(pr.promised_by_utc AS TIMESTAMP))), 0) "
            f"FROM promises pr JOIN {p.deliveries} d USING (parcel_id) WHERE pr.hub = '{hub}' AND d.delivered_utc IS NOT NULL"
        ),
        "delivered_rows": f"SELECT COUNT(*) FROM {p.landing} WHERE hub = '{hub}' AND event = 'DELIVERED'",
        "null_ts_rate": (
            f"SELECT COALESCE(AVG(CASE WHEN TRY_CAST(scan_ts_local AS TIMESTAMP) IS NULL THEN 1.0 ELSE 0.0 END), 0) "
            f"FROM {p.landing} WHERE hub = '{hub}'"
        ),
    }


@dataclass
class Snapshot:
    feed: list[dict[str, str]]
    promises: list[dict[str, str]]


def make_snapshot(p: Platform, rng: random.Random, window_end: datetime) -> Snapshot:
    feed: list[dict[str, str]] = []
    promises: list[dict[str, str]] = []
    n = 0
    for hub in p.hub_codes:
        for _ in range(rng.randint(180, 260)):
            n += 1
            pid = f"PCL-{n:06d}"
            promised = window_end - timedelta(minutes=rng.uniform(0, 60))
            slack = rng.gauss(45, 45) if rng.random() < 0.72 else rng.gauss(420, 60)
            delivered = promised - timedelta(minutes=slack)
            fmt = "v1" if hub in p.v1_hubs else "v2"
            local = delivered + IST if fmt == "v1" else delivered
            promises.append({"parcel_id": pid, "hub": hub, "promised_by_utc": promised.strftime("%Y-%m-%d %H:%M:%S")})
            feed.append(
                {
                    "parcel_id": pid,
                    "hub": hub,
                    "event": "PICKUP",
                    "fmt": fmt,
                    "scan_ts_local": (local - timedelta(hours=rng.uniform(3, 8))).strftime("%Y-%m-%d %H:%M:%S"),
                    "ingest_lag_min": str(rng.randint(0, 9)),
                }
            )
            feed.append(
                {
                    "parcel_id": pid,
                    "hub": hub,
                    "event": "DELIVERED",
                    "fmt": fmt,
                    "scan_ts_local": local.strftime("%Y-%m-%d %H:%M:%S"),
                    "ingest_lag_min": str(rng.randint(0, 9)),
                }
            )
    return Snapshot(feed, promises)


def to_csv(rows: list[dict[str, str]]) -> str:
    if not rows:
        return ""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0].keys()), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def evaluate(
    p: Platform, sql: dict[str, str], config: dict[str, str], feed: list[dict[str, str]], promises: list[dict[str, str]]
) -> dict[str, dict[str, float]]:
    """Component health per hub for one version of the pipeline."""
    state = ReplayState(
        sql=sql, config=config, tables={p.feed_table: to_csv(feed), "promises": to_csv(promises)}, pipeline=PIPELINE
    )
    queries = {f"{hub}|{name}": q for hub in p.hub_codes for name, q in component_queries(p, hub).items()}
    flat = run_queries(state, queries, ReplayConfig())
    out: dict[str, dict[str, float]] = {hub: {} for hub in p.hub_codes}
    for key, value in flat.items():
        hub, name = key.split("|")
        out[hub][name] = value
    return out
