"""Twelve small incidents written in the export formats of real tools, with the cause known by construction.

They do not come from the simulator: each one is written by hand here, in the layout that the tool itself uses, and with
different names, so they test whether Alibi copes with bundles it was not built around. The set was frozen (see
FROZEN.json) before Alibi was run on it.

    python -m evaluation.tool_formats.build_v1        # writes v1/bundles/ and truth/
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent / "v1"
T = lambda s: datetime.fromisoformat(s).replace(tzinfo=UTC)  # noqa: E731
Z = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
FILES: dict[str, dict[str, object]] = {}
TRUTH: dict[str, dict[str, object]] = {}


def bundle(name: str, truth: dict[str, object], files: dict[str, object]) -> None:
    FILES[name], TRUTH[name] = files, {"incident": name, **truth}


def jsonl(rows: list[dict]) -> str:
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def cloud_log(ts: datetime, severity: str, text: str, **labels: str) -> dict:
    kind = "cloud_run_job" if "job_name" in labels else "k8s_container"
    return {
        "insertId": hashlib.md5(f"{ts}{text}".encode()).hexdigest()[:14],
        "timestamp": Z(ts),
        "severity": severity,
        "resource": {"type": kind, "labels": {"project_id": "acme-data", "location": "asia-south1", **labels}},
        "textPayload": text,
        "logName": "projects/acme-data/logs/run.googleapis.com%2Fstderr",
    }


def audit(ts: datetime, method: str, resource: str, who: str, **extra: object) -> dict:
    return {
        "insertId": hashlib.md5(f"{ts}{method}".encode()).hexdigest()[:12],
        "timestamp": Z(ts),
        "severity": "NOTICE",
        "logName": "projects/acme-data/logs/cloudaudit.googleapis.com%2Factivity",
        "protoPayload": {
            "@type": "type.googleapis.com/google.cloud.audit.AuditLog",
            "methodName": method,
            "resourceName": resource,
            "authenticationInfo": {"principalEmail": who},
            **extra,
        },
    }


def commit(sha: str, when: str, who: str, message: str, files: list[tuple[str, str]]) -> dict:
    return {
        "sha": sha,
        "commit": {
            "message": message,
            "author": {"name": who, "email": f"{who}@acme.example", "date": when},
            "committer": {"name": "GitHub", "email": "noreply@github.com", "date": when},
        },
        "files": [
            {"filename": f, "status": "modified", "changes": p.count("\n+") + p.count("\n-"), "patch": p} for f, p in files
        ],
    }


def series(
    start: datetime, hours: int, base: float, swing: float, seed: int, broken_from: datetime | None, factor: float
) -> list:
    rng, out = random.Random(seed), []
    for h in range(hours):
        t = start + timedelta(hours=h)
        v = base + swing * math.sin((t.hour - 6) / 24 * 2 * math.pi) + rng.gauss(0, base * 0.015)
        out.append((t, v * factor if broken_from and t >= broken_from else v))
    return out


def prom(name: str, labels: dict[str, str], points: list) -> dict:
    values = [[int(t.timestamp()), f"{v:.3f}"] for t, v in points]
    return {"metric": {"__name__": name, **labels}, "values": values}


def build() -> None:
    # 1. Quota: a commit raises concurrency, the API answers 429. A louder, older error is unrelated.
    t = T("2026-11-18T09:00:00")
    logs = [
        cloud_log(t - timedelta(hours=60 - i), "INFO", f"fetched page batch={4400 + i} status=200", job_name="rate-card-sync")
        for i in range(58)
    ]
    logs += [
        cloud_log(
            t - timedelta(minutes=110 - 9 * i),
            "ERROR",
            f"googleapiclient.errors.HttpError: 429 Quota exceeded for quota metric 'Read requests' and limit 'Read requests per minute per user', max_workers=64 batch={4460 + i}",
            job_name="rate-card-sync",
        )
        for i in range(12)
    ]
    logs += [
        cloud_log(
            t - timedelta(hours=60) + timedelta(minutes=25 * i),
            "ERROR",
            f"thumbnail worker: cannot identify image file part-{i}",
            job_name="label-thumbnailer",
        )
        for i in range(140)
    ]
    bundle(
        "tf_quota_concurrency",
        {"verdict": "incident", "cause": ["c41f0b7"], "class": "API and external dependency"},
        {
            "alertmanager.json": {
                "receiver": "data-oncall",
                "status": "firing",
                "alerts": [
                    {
                        "status": "firing",
                        "labels": {"alertname": "JobErrorRateHigh", "job_name": "rate-card-sync", "severity": "page"},
                        "annotations": {"summary": "rate-card-sync error ratio above 50% for 30m"},
                        "startsAt": Z(t),
                        "endsAt": "0001-01-01T00:00:00Z",
                    }
                ],
            },
            "cloud_logging_export.json": sorted(logs, key=lambda r: r["timestamp"]),
            "github_commits.json": [
                commit(
                    "c41f0b7d2a9e4c1b8f6035d7e9a1b2c3d4e5f607",
                    "2026-11-18T06:52:11Z",
                    "meera",
                    "Speed up rate card sync",
                    [
                        (
                            "jobs/rate_card_sync/fetch.py",
                            "@@ -14,7 +14,7 @@\n-    with ThreadPoolExecutor(max_workers=8) as pool:\n+    with ThreadPoolExecutor(max_workers=64) as pool:\n",
                        )
                    ],
                ),
                commit(
                    "7be2290aa1c34d5e6f708192a3b4c5d6e7f80123",
                    "2026-11-17T12:10:45Z",
                    "tomas",
                    "Docs: describe label thumbnailer",
                    [("docs/thumbnailer.md", "@@ -1,2 +1,3 @@\n # Thumbnailer\n+Runs every 25 minutes.\n")],
                ),
            ],
        },
    )
    # 2. Timezone bug in SQL: no errors at all, only a number that is too low.
    t = T("2026-11-25T05:00:00")
    bad = T("2026-11-24T19:00:00")
    pts = series(t - timedelta(days=15), 15 * 24 + 1, 8200, 900, 7, bad, 0.71)
    bundle(
        "tf_sql_timezone",
        {"verdict": "incident", "cause": ["5d90ac3"], "class": "Data transformation and SQL"},
        {
            "jira_DATA-2291.json": {
                "key": "DATA-2291",
                "fields": {
                    "summary": "Orders per hour dashboard is about 30% too low",
                    "description": "orders_per_hour on the ops dashboard dropped last night and has stayed low. Nothing is failing as far as we can see.",
                    "created": "2026-11-25T05:00:00.000+0000",
                    "priority": {"name": "High"},
                },
            },
            "prometheus_orders.json": {
                "status": "success",
                "data": {"resultType": "matrix", "result": [prom("orders_per_hour", {"table": "orders_hourly"}, pts)]},
            },
            "git_log.txt": "commit 5d90ac3e7f1b2c4d5e6f708192a3b4c5d6e7f809\nAuthor: Lena Fischer <lena@acme.example>\nDate:   Tue Nov 24 18:41:09 2026 +0000\n\n    orders_hourly: tidy up date filter\n\ndiff --git a/models/orders_hourly.sql b/models/orders_hourly.sql\nindex 88a1b2c..91d2e3f 100644\n--- a/models/orders_hourly.sql\n+++ b/models/orders_hourly.sql\n@@ -3,5 +3,5 @@ SELECT TIMESTAMP_TRUNC(created_at, HOUR) AS hour, COUNT(*) AS orders\n FROM raw.orders\n-WHERE DATE(created_at, 'Asia/Kolkata') = CURRENT_DATE('Asia/Kolkata')\n+WHERE DATE(created_at) = CURRENT_DATE()\n GROUP BY 1\n\ncommit 1f0e9d8c7b6a594837261504f3e2d1c0b9a8f7e6\nAuthor: Sam Okoro <sam@acme.example>\nDate:   Mon Nov 23 10:02:30 2026 +0000\n\n    ci: cache pip wheels\n\ndiff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n--- a/.github/workflows/ci.yml\n+++ b/.github/workflows/ci.yml\n@@ -9,3 +9,4 @@\n+      - uses: actions/cache@v4\n",
            "models/orders_hourly.sql": "CREATE OR REPLACE TABLE mart.orders_hourly AS\nSELECT TIMESTAMP_TRUNC(created_at, HOUR) AS hour, COUNT(*) AS orders\nFROM raw.orders\nWHERE DATE(created_at) = CURRENT_DATE()\nGROUP BY 1\n",
        },
    )
    # 3. Expired certificate: nothing was changed, so the cause is only in the job's own error.
    t = T("2026-10-30T00:20:00")
    lines = []
    for d in range(4, 0, -1):
        day = t - timedelta(days=d)
        lines += [
            f"[{(day).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]}+0000] {{taskinstance.py:1157}} INFO - Starting attempt 1 of 3",
            f"[{(day + timedelta(minutes=3)).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]}+0000] {{taskinstance.py:1400}} INFO - Marking task as SUCCESS. dag_id=partner_manifest, task_id=pull_manifest",
        ]
    for a in range(3):
        at = t - timedelta(minutes=15 - 5 * a)
        stamp = at.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
        lines += [
            f"[{stamp}+0000] {{taskinstance.py:1157}} INFO - Starting attempt {a + 1} of 3",
            f"[{stamp}+0000] {{taskinstance.py:1824}} ERROR - Task failed with exception",
            "Traceback (most recent call last):",
            '  File "/opt/airflow/dags/partner_manifest.py", line 41, in pull',
            f"[{stamp}+0000] {{logging_mixin.py:150}} ERROR - ssl.SSLCertVerificationError: certificate verify failed: certificate has expired (_ssl.c:1129) host=sftp-gw.partner.example",
            f"[{stamp}+0000] {{taskinstance.py:1345}} ERROR - Marking task as FAILED. dag_id=partner_manifest, task_id=pull_manifest",
        ]
    bundle(
        "tf_expired_certificate",
        {
            "verdict": "incident",
            "cause": ["certificate has expired"],
            "class": "Authentication and connectivity",
            "or_unknown_with": "certificate",
        },
        {
            "pager.txt": "Airflow: dag partner_manifest failed at 2026-10-30 00:20 UTC (task pull_manifest, 3 attempts)",
            "airflow/dag_id=partner_manifest/task_id=pull_manifest/attempts.log": "\n".join(lines) + "\n",
            "dags/partner_manifest.py": "from airflow import DAG\nfrom airflow.operators.python import PythonOperator\n\nwith DAG('partner_manifest', schedule='5 0 * * *') as dag:\n    pull = PythonOperator(task_id='pull_manifest', python_callable=None)\n    load = PythonOperator(task_id='load_manifest', python_callable=None)\n    pull >> load\n",
        },
    )
    # 4. Kubernetes memory limit lowered in a values file; pods are OOM-killed.
    t = T("2026-12-02T14:30:00")
    ev = [
        {
            "type": "Normal",
            "reason": "Pulled",
            "message": "Container image already present on machine",
            "involvedObject": {"kind": "Pod", "name": f"geo-enricher-6c9d7f5b4d-{s}", "namespace": "prod"},
            "lastTimestamp": Z(t - timedelta(hours=30 - i)),
            "count": 1,
        }
        for i, s in enumerate(("x7k2p", "q4m9z", "b8n3w"))
    ]
    ev += [
        {
            "type": "Warning",
            "reason": "OOMKilling",
            "message": f"Memory cgroup out of memory: Killed process {3100 + i} (java), limit 768Mi",
            "involvedObject": {"kind": "Pod", "name": f"geo-enricher-7f8b9c6d5e-{s}", "namespace": "prod"},
            "lastTimestamp": Z(t - timedelta(minutes=50 - 11 * i)),
            "count": 1,
        }
        for i, s in enumerate(("h2v5t", "m6r8c", "p9d4x", "z3f7k"))
    ]
    ev += [
        {
            "type": "Warning",
            "reason": "BackOff",
            "message": "Back-off restarting failed container",
            "involvedObject": {"kind": "Pod", "name": "geo-enricher-7f8b9c6d5e-h2v5t", "namespace": "prod"},
            "lastTimestamp": Z(t - timedelta(minutes=8)),
            "count": 14,
        }
    ]
    bundle(
        "tf_k8s_memory_limit",
        {"verdict": "incident", "cause": ["e07d3aa"], "class": "Infrastructure and configuration"},
        {
            "alert.json": {
                "version": "4",
                "groupKey": "x",
                "alerts": [
                    {
                        "status": "firing",
                        "labels": {
                            "alertname": "KubePodCrashLooping",
                            "deployment": "geo-enricher",
                            "namespace": "prod",
                            "severity": "critical",
                        },
                        "annotations": {"description": "Deployment prod/geo-enricher has been restarting for 30 minutes"},
                        "startsAt": Z(t),
                    }
                ],
            },
            "kubectl_get_events.json": {"apiVersion": "v1", "kind": "List", "items": ev},
            "commits.json": [
                commit(
                    "e07d3aa94c1b2d3e4f5061728394a5b6c7d8e9f0",
                    "2026-12-02T13:22:40Z",
                    "ravi",
                    "Cut memory requests to save cost",
                    [
                        (
                            "deploy/geo-enricher/values.yaml",
                            "@@ -8,3 +8,3 @@ resources:\n   limits:\n-    memory: 3Gi\n+    memory: 768Mi\n     cpu: 1\n",
                        )
                    ],
                ),
                commit(
                    "19ab44c0d1e2f30415263748596a7b8c9d0e1f2a",
                    "2026-12-02T11:05:02Z",
                    "ines",
                    "Bump invoice-api to 3.4.1",
                    [("deploy/invoice-api/values.yaml", "@@ -2,2 +2,2 @@\n-  tag: 3.4.0\n+  tag: 3.4.1\n")],
                ),
            ],
        },
    )
    # 5. Vendor outage on a status page; a commit on the same job, two days earlier, is innocent.
    t = T("2026-11-06T16:00:00")
    logs = [
        {
            "timestamp": Z(t - timedelta(hours=70 - 2 * i)),
            "severity": "INFO",
            "message": "job completed successfully",
            "job": "address-geocoder",
            "rows": 5100 + i,
        }
        for i in range(33)
    ]
    logs += [
        {
            "timestamp": Z(t - timedelta(minutes=95 - 6 * i)),
            "severity": "ERROR",
            "message": "HTTPError: 503 Service Unavailable for url: https://api.mapvendor.example/v1/geocode",
            "job": "address-geocoder",
        }
        for i in range(15)
    ]
    bundle(
        "tf_vendor_outage",
        {"verdict": "incident", "cause": ["9qk1x7z"], "class": "API and external dependency"},
        {
            "signal.json": {
                "type": "job_failure",
                "job": "address-geocoder",
                "status": "FAILED",
                "finished_at": Z(t),
                "timestamp": Z(t),
                "error": "503 Service Unavailable",
            },
            "app_logs.jsonl": jsonl(logs),
            "mapvendor_status_page.json": {
                "page": {"id": "k1", "name": "MapVendor", "url": "https://status.mapvendor.example"},
                "incidents": [
                    {
                        "id": "9qk1x7z",
                        "name": "Elevated error rates on Geocoding API",
                        "status": "monitoring",
                        "impact": "major",
                        "created_at": Z(t - timedelta(minutes=101)),
                        "started_at": Z(t - timedelta(minutes=101)),
                        "resolved_at": None,
                        "components": [{"name": "Geocoding API"}],
                        "incident_updates": [
                            {
                                "body": "We are investigating 503 responses from the geocoding endpoint.",
                                "created_at": Z(t - timedelta(minutes=80)),
                            }
                        ],
                    }
                ],
            },
            "git_log.txt": "commit ab12cd34ef567890ab12cd34ef567890ab12cd34\nAuthor: Kofi Mensah <kofi@acme.example>\nDate:   Wed Nov 4 09:15:00 2026 +0000\n\n    address-geocoder: log row counts\n\n jobs/address_geocoder/main.py | 3 +++\n 1 file changed, 3 insertions(+)\n",
        },
    )
    # 6. dbt: a not_null test fails because an upstream model changed its join.
    t = T("2026-11-11T03:40:00")
    good = {
        "metadata": {"generated_at": Z(t - timedelta(days=1)), "dbt_version": "1.8.3"},
        "results": [
            {
                "unique_id": f"model.acme.{m}",
                "status": "success",
                "timing": [
                    {
                        "name": "execute",
                        "started_at": Z(t - timedelta(days=1)),
                        "completed_at": Z(t - timedelta(days=1) + timedelta(minutes=2)),
                    }
                ],
                "adapter_response": {"rows_affected": 20210},
            }
            for m in ("stg_routes", "int_stop_costs", "fct_route_costs")
        ]
        + [
            {
                "unique_id": "test.acme.not_null_fct_route_costs_driver_rate.8f3a",
                "status": "pass",
                "failures": 0,
                "timing": [{"name": "execute", "started_at": Z(t - timedelta(days=1)), "completed_at": Z(t - timedelta(days=1))}],
            }
        ],
    }
    now = json.loads(json.dumps(good).replace(Z(t - timedelta(days=1)), Z(t)))
    now["results"][3] |= {"status": "fail", "failures": 1874, "message": "Got 1874 results, configured to fail if != 0"}
    bundle(
        "tf_dbt_join",
        {"verdict": "incident", "cause": ["b6620fe"], "class": "Data transformation and SQL"},
        {
            "dbt/run_results_previous.json": good,
            "dbt/run_results.json": now,
            "dbt/manifest.json": {
                "metadata": {"project_name": "acme"},
                "nodes": {
                    "model.acme.stg_routes": {"depends_on": {"nodes": ["source.acme.tms.routes"]}},
                    "model.acme.int_stop_costs": {
                        "depends_on": {"nodes": ["model.acme.stg_routes", "source.acme.hr.driver_rates"]}
                    },
                    "model.acme.fct_route_costs": {"depends_on": {"nodes": ["model.acme.int_stop_costs"]}},
                    "test.acme.not_null_fct_route_costs_driver_rate.8f3a": {
                        "depends_on": {"nodes": ["model.acme.fct_route_costs"]}
                    },
                },
            },
            "slack_alert.json": {
                "text": "dbt test failed",
                "test": "not_null_fct_route_costs_driver_rate",
                "status": "fail",
                "failures": 1874,
                "ts": str(int((t + timedelta(minutes=4)).timestamp())),
            },
            "commits.json": [
                commit(
                    "b6620fe5a4b3c2d1e0f9a8b7c6d5e4f3a2b1c0d9",
                    "2026-11-10T15:30:00Z",
                    "anouk",
                    "Keep stops without a rate card",
                    [
                        (
                            "models/intermediate/int_stop_costs.sql",
                            "@@ -6,3 +6,3 @@\n from {{ ref('stg_routes') }} r\n-join {{ source('hr', 'driver_rates') }} d using (driver_id)\n+left join {{ source('hr', 'driver_rates') }} d using (driver_id)\n",
                        )
                    ],
                ),
                commit(
                    "0c9d8e7f6a5b4c3d2e1f00112233445566778899",
                    "2026-11-10T16:12:00Z",
                    "tomas",
                    "Add exposures for finance dashboard",
                    [("models/exposures.yml", "@@ -1,1 +1,5 @@\n+exposures:\n+  - name: finance\n")],
                ),
            ],
        },
    )
    # 7. BigQuery job list: a type change upstream breaks the insert.
    t = T("2026-12-09T07:10:00")
    ref = lambda d, n: {"project_id": "acme-data", "dataset_id": d, "table_id": n}  # noqa: E731
    jobs = []
    for d in range(5, -1, -1):
        at = t - timedelta(days=d, minutes=10)
        jobs.append(
            {
                "job_id": f"bquxjob_{d}a1",
                "creation_time": Z(at),
                "start_time": Z(at),
                "end_time": Z(at + timedelta(seconds=41)),
                "statement_type": "INSERT",
                "state": "DONE",
                "destination_table": ref("mart", "parcel_weights"),
                "referenced_tables": [ref("raw", "scale_readings")],
                "error_result": None
                if d
                else {
                    "reason": "invalidQuery",
                    "location": "query",
                    "message": "Query column 3 has type STRING which cannot be inserted into column weight_kg, which has type FLOAT64 at [4:1]",
                },
            }
        )
    bundle(
        "tf_bigquery_type",
        {"verdict": "incident", "cause": ["3fa8d10"], "class": "Schema and data contract"},
        {
            "incident.json": {
                "incident": {
                    "incident_id": "0.nq1",
                    "policy_name": "Scheduled query failed",
                    "condition_name": "parcel_weights insert failed",
                    "resource": {"type": "bigquery_dts_config", "labels": {"table_id": "parcel_weights"}},
                    "started_at": int(t.timestamp()),
                    "state": "open",
                    "summary": "Scheduled query for mart.parcel_weights failed",
                },
                "version": "1.2",
            },
            "information_schema_jobs.json": jobs,
            "git/log.txt": "commit 3fa8d10b2c3d4e5f60718293a4b5c6d7e8f90a1b\nAuthor: Jun Park <jun@acme.example>\nDate:   Tue Dec 8 13:47:55 2026 +0000\n\n    scale gateway: send weight_kg as text to keep trailing zeros\n\n gateway/scale_readings/encoder.go | 6 +++---\n gateway/scale_readings/schema.json | 2 +-\n 2 files changed, 4 insertions(+), 4 deletions(-)\n\ncommit 77c0b1a29384756f0e1d2c3b4a5968778695a4b3\nAuthor: Lena Fischer <lena@acme.example>\nDate:   Tue Dec 8 09:12:10 2026 +0000\n\n    mart: partition route_costs by day\n\n sql/route_costs.sql | 1 +\n 1 file changed, 1 insertion(+)\n",
        },
    )
    # 8. Moved export path: OpenLineage events and a job that cannot find its file. An unrelated job is louder.
    t = T("2026-11-20T04:30:00")
    ol = []
    for d in range(6, -1, -1):
        at = t - timedelta(days=d, minutes=20)
        ol.append(
            {
                "eventType": "COMPLETE",
                "eventTime": Z(at - timedelta(minutes=30)),
                "job": {"namespace": "acme", "name": "warehouse_export"},
                "run": {"runId": f"a{d}"},
                "inputs": [{"namespace": "pg", "name": "wms.stock"}],
                "outputs": [{"namespace": "gs", "name": "stock_export"}],
            }
        )
        ev8 = {
            "eventType": "COMPLETE" if d else "FAIL",
            "eventTime": Z(at),
            "job": {"namespace": "acme", "name": "stock_loader"},
            "run": {"runId": f"b{d}"},
            "inputs": [{"namespace": "gs", "name": "stock_export"}],
            "outputs": [{"namespace": "bq", "name": "stock_levels"}],
        }
        if not d:
            ev8["run"]["facets"] = {
                "errorMessage": {
                    "message": "FileNotFoundError: gs://acme-exports/stock/2026-11-20/part-000.parquet: No such object",
                    "programmingLanguage": "PYTHON",
                }
            }
        ol.append(ev8)
    noisy = [
        cloud_log(
            t - timedelta(minutes=14 * i), "ERROR", f"POST /collect 400 bad payload trace={9000 + i}", service_name="web-beacon"
        )
        for i in range(180)
    ]
    bundle(
        "tf_moved_path",
        {"verdict": "incident", "cause": ["d2217cb"], "class": "Data pipeline"},
        {
            "alert.json": {
                "alert": "Dataset stale",
                "table": "stock_levels",
                "message": "stock_levels has no rows for 2026-11-20",
                "fired_at": Z(t),
            },
            "openlineage_events.jsonl": jsonl(ol),
            "service_logs.json": sorted(noisy, key=lambda r: r["timestamp"]),
            "commits.json": [
                commit(
                    "d2217cbf0a1b2c3d4e5f60718293a4b5c6d7e8f9",
                    "2026-11-19T17:08:31Z",
                    "sam",
                    "Write warehouse exports by region",
                    [
                        (
                            "jobs/warehouse_export/writer.py",
                            '@@ -22,3 +22,3 @@\n-    path = f"gs://acme-exports/stock/{day}/part-{n:03d}.parquet"\n+    path = f"gs://acme-exports/stock/region={region}/{day}/part-{n:03d}.parquet"\n',
                        )
                    ],
                ),
                commit(
                    "f00dcafe11223344556677889900aabbccddeeff",
                    "2026-11-19T18:20:00Z",
                    "kofi",
                    "web-beacon: accept v2 payloads",
                    [("services/web_beacon/app.py", "@@ -3,1 +3,2 @@\n+ACCEPT_V2 = True\n")],
                ),
            ],
        },
    )
    # 9. False alarm: a flaky job failed once and its retry worked, as it does every few days.
    t = T("2026-11-14T08:00:00")
    runs = []
    for i in range(80):
        at = t - timedelta(hours=6 * (79 - i))
        flaky = i % 7 == 2 or i == 79
        runs.append(
            {
                "dag_id": "fx_rates",
                "task_id": "download_rates",
                "state": "failed" if flaky else "success",
                "start_date": Z(at),
                "end_date": Z(at + timedelta(minutes=1)),
                "try_number": 1,
            }
        )
        if flaky:
            runs.append(
                {
                    "dag_id": "fx_rates",
                    "task_id": "download_rates",
                    "state": "success",
                    "start_date": Z(at + timedelta(minutes=5)),
                    "end_date": Z(at + timedelta(minutes=6)),
                    "try_number": 2,
                }
            )
    bundle(
        "tf_flaky_retry",
        {"verdict": "false_alarm", "cause": [], "class": "False alarm"},
        {
            "signal.json": {
                "dag_id": "fx_rates",
                "task_id": "download_rates",
                "state": "failed",
                "start_date": Z(t),
                "timestamp": Z(t + timedelta(minutes=2)),
                "message": "Task download_rates failed: ReadTimeout",
            },
            "airflow_task_instances.json": {"task_instances": runs, "total_entries": len(runs)},
        },
    )
    # 10. Not enough evidence: a complaint, and logs that show nothing wrong.
    t = T("2026-11-28T10:00:00")
    bundle(
        "tf_not_enough_evidence",
        {"verdict": "unknown", "cause": [], "class": "Missing evidence"},
        {
            "ticket.txt": "Finance says the driver payout export looks off this month. Can someone check? Raised 2026-11-28 10:00 UTC.",
            "payout.log": "".join(
                f"{Z(t - timedelta(hours=5 * i))} INFO payout-export wrote file payouts-{i}.csv\n" for i in range(9, -1, -1)
            ),
        },
    )
    # 11. A firewall rule was deleted; the job's database connection times out.
    t = T("2026-12-04T22:15:00")
    logs = [
        cloud_log(
            t - timedelta(hours=12 * i, minutes=30), "INFO", "job completed successfully, rows=88120", job_name="crm-replica-sync"
        )
        for i in range(9, 0, -1)
    ]
    logs += [
        cloud_log(
            t - timedelta(minutes=30 - 7 * i),
            "ERROR",
            'psycopg2.OperationalError: connection to server at "10.20.0.14", port 5432 failed: Connection timed out. Is the server running on that host and accepting TCP/IP connections?',
            job_name="crm-replica-sync",
        )
        for i in range(4)
    ]
    bundle(
        "tf_firewall_deleted",
        {"verdict": "incident", "cause": ["allow-crm-db"], "class": "Authentication and connectivity"},
        {
            "alert.json": {
                "incident": {
                    "incident_id": "0.zz9",
                    "policy_name": "Cloud Run job failing",
                    "condition_name": "crm-replica-sync failed executions",
                    "resource": {"type": "cloud_run_job", "labels": {"job_name": "crm-replica-sync"}},
                    "started_at": int(t.timestamp()),
                    "state": "open",
                    "summary": "crm-replica-sync has failed 4 times",
                }
            },
            "logs/crm.json": logs,
            "logs/audit.json": [
                audit(
                    t - timedelta(minutes=72),
                    "v1.compute.firewalls.delete",
                    "projects/acme-data/global/firewalls/allow-crm-db-5432",
                    "netadmin@acme.example",
                    request={"@type": "type.googleapis.com/compute.firewalls.delete"},
                ),
                audit(
                    t - timedelta(hours=20),
                    "google.cloud.bigquery.v2.TableService.InsertTable",
                    "projects/acme-data/datasets/tmp/tables/scratch_41",
                    "lena@acme.example",
                ),
                audit(t - timedelta(hours=3), "storage.buckets.get", "projects/_/buckets/acme-exports", "kofi@acme.example"),
            ],
        },
    )
    # 12. A configuration value halves throughput; nothing fails.
    t = T("2026-11-30T12:00:00")
    bad = T("2026-11-30T07:00:00")
    start = t - timedelta(days=14)
    bundle(
        "tf_config_throughput",
        {"verdict": "incident", "cause": ["batch_max_messages", "CHG0041877"], "class": "Infrastructure and configuration"},
        {
            "alertmanager_webhook.json": {
                "status": "firing",
                "alerts": [
                    {
                        "status": "firing",
                        "labels": {"alertname": "ScanThroughputLow", "service": "scan-writer", "severity": "warning"},
                        "annotations": {"summary": "scan_writer_rows_per_minute is below 2500", "value": "1630"},
                        "startsAt": Z(t),
                    }
                ],
            },
            "prometheus_query_range.json": {
                "status": "success",
                "data": {
                    "resultType": "matrix",
                    "result": [
                        prom(
                            "scan_writer_rows_per_minute",
                            {"service": "scan-writer"},
                            series(start, 14 * 24 + 1, 3400, 260, 21, bad, 0.48),
                        ),
                        prom(
                            "scan_reader_rows_per_minute",
                            {"service": "scan-reader"},
                            series(start, 14 * 24 + 1, 3420, 260, 22, None, 1.0),
                        ),
                    ],
                },
            },
            "servicenow_changes.csv": "number,opened_at,start_date,cmdb_ci,short_description,description,assigned_to\nCHG0041877,2026-11-29 15:00:00,2026-11-30 06:45:00,scan-writer,Tune scan-writer batching,Set batch_max_messages from 500 to 50 to cut latency,Ravi K\nCHG0041869,2026-11-28 10:00:00,2026-11-30 02:00:00,office-wifi,Replace access point,Level 2 access point swap,IT desk\n",
            "topology.yaml": "edges:\n  - {from: scan-reader, to: scan-writer}\n  - {from: scan-writer, to: scans_table}\n",
        },
    )


def write() -> None:
    build()
    for sub in ("bundles", "truth"):
        shutil.rmtree(HERE / sub, ignore_errors=True)
    digest = hashlib.sha256()
    for name in sorted(FILES):
        for rel, content in sorted(FILES[name].items()):
            path = HERE / "bundles" / name / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            text = content if isinstance(content, str) else json.dumps(content, indent=1) + "\n"
            path.write_text(text)
            digest.update(f"{name}/{rel}\n{text}".encode())
        (HERE / "truth").mkdir(exist_ok=True)
        truth = json.dumps(TRUTH[name], indent=1) + "\n"
        (HERE / "truth" / f"{name}.json").write_text(truth)
        digest.update(truth.encode())
    print(len(FILES), "incidents,", digest.hexdigest())


if __name__ == "__main__":
    write()
