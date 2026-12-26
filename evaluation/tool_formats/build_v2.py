"""A second set of twelve incidents in real tool formats, written after the readers were fixed on the first set.

Other tools, other failures and other names than in v1. Frozen before Alibi was run on it (see v2/FROZEN.json).

    python -m evaluation.tool_formats.build_v2        # writes v2/bundles and v2/truth
"""

from __future__ import annotations

import random
from datetime import timedelta

from evaluation.tool_formats import build_v1 as kit
from evaluation.tool_formats.build_v1 import T, Z, bundle, cloud_log, commit, jsonl, series

kit.HERE = kit.HERE.parent / "v2"
D = timedelta


def build() -> None:
    kit.FILES.clear()
    kit.TRUTH.clear()

    # 1. A release breaks a Java service. Log4j lines without a zone, deployments from Argo CD.
    t = T("2026-11-03T10:45:00")
    fmt = lambda d: d.strftime("%Y-%m-%d %H:%M:%S,%f")[:-3]  # noqa: E731
    log = [
        f"{fmt(t - D(hours=50 - i))} INFO  [consumer-1] c.a.hub.SortPlanner - planned 412 parcels run={7000 + i}"
        for i in range(49)
    ]
    for i in range(7):
        at = t - D(minutes=34 - 5 * i)
        log += [
            f'{fmt(at)} ERROR [consumer-1] c.a.hub.SortPlanner - java.lang.NullPointerException: Cannot invoke "Dimensions.volume()" because "parcel.dimensions" is null',
            "\tat com.acme.hub.SortPlanner.plan(SortPlanner.java:88)",
            "\tat com.acme.hub.Main.run(Main.java:31)",
        ]
    bundle(
        "tg_bad_release",
        {"verdict": "incident", "cause": ["2.18.0"], "class": "Application code"},
        {
            "opsgenie_alert.json": {
                "action": "Create",
                "alert": {
                    "alertId": "0a1",
                    "message": "sort-planner error rate critical",
                    "entity": "sort-planner",
                    "priority": "P1",
                    "createdAt": int(t.timestamp() * 1000),
                    "description": "Consumers of sort-planner are failing",
                },
            },
            "sort-planner.log": "\n".join(log) + "\n",
            "argocd_history.json": [
                {"app": "sort-planner", "revision": "2.17.3", "deployedAt": Z(t - D(days=6)), "initiatedBy": "ci"},
                {"app": "sort-planner", "revision": "2.18.0", "deployedAt": Z(t - D(minutes=41)), "initiatedBy": "ci"},
                {"app": "returns-portal", "revision": "9.2.1", "deployedAt": Z(t - D(minutes=55)), "initiatedBy": "ci"},
            ],
        },
    )
    # 2. An Avro field changes type; the consumer's registry check rejects it. Changes as patch files.
    t = T("2026-10-21T06:20:00")
    logs = [
        cloud_log(
            t - D(hours=40 - i),
            "INFO",
            f"committed offsets topic=pod.scans partition=3 offset={81000 + 900 * i}",
            container_name="scan-ingestor",
        )
        for i in range(39)
    ]
    logs += [
        cloud_log(
            t - D(minutes=26 - 3 * i),
            "ERROR",
            "org.apache.avro.AvroTypeException: Found string, expecting double: field signature_score in topic pod.scans",
            container_name="scan-ingestor",
        )
        for i in range(8)
    ]
    bundle(
        "tg_avro_contract",
        {"verdict": "incident", "cause": ["signature_score"], "class": "Schema and data contract"},
        {
            "webhook.json": {
                "receiver": "t",
                "alerts": [
                    {
                        "status": "firing",
                        "labels": {"alertname": "ConsumerStuck", "container": "scan-ingestor"},
                        "annotations": {"summary": "scan-ingestor has not committed offsets for 25 minutes"},
                        "startsAt": Z(t),
                    }
                ],
            },
            "logging.json": logs,
            "patches/0001-handheld-send-signature-score-as-text.patch": 'From 4ce1d09a77b1 Mon Sep 17 00:00:00 2001\nFrom: Noor A <noor@acme.example>\nDate: Wed, 21 Oct 2026 05:31:00 +0000\nSubject: [PATCH] handheld: send signature_score as text\n\n---\n schemas/pod_scan.avsc | 2 +-\n 1 file changed, 1 insertion(+), 1 deletion(-)\n\ndiff --git a/schemas/pod_scan.avsc b/schemas/pod_scan.avsc\n--- a/schemas/pod_scan.avsc\n+++ b/schemas/pod_scan.avsc\n@@ -9,3 +9,3 @@\n-    {"name": "signature_score", "type": "double"},\n+    {"name": "signature_score", "type": "string"},\n',
            "patches/0002-docs-link-to-style-guide.patch": "From 5df2e10b88c2 Mon Sep 17 00:00:00 2001\nFrom: Noor A <noor@acme.example>\nDate: Wed, 21 Oct 2026 05:44:00 +0000\nSubject: [PATCH] docs: link to the style guide\n\ndiff --git a/docs/index.md b/docs/index.md\n--- a/docs/index.md\n+++ b/docs/index.md\n@@ -1,1 +1,2 @@\n+See the style guide.\n",
        },
    )
    # 3. A warehouse role loses a grant. Query history and grants as CSV exports with upper-case names.
    t = T("2026-11-17T02:05:00")
    rows = ["QUERY_ID,START_TIME,END_TIME,USER_NAME,ROLE_NAME,TASK_NAME,EXECUTION_STATUS,ERROR_MESSAGE,ROWS_PRODUCED"]
    for d in range(9, 0, -1):
        rows.append(
            f"01b{d}-aa,{Z(t - D(days=d, minutes=5))},{Z(t - D(days=d, minutes=3))},SVC_LOADER,LOADER_RL,LOAD_CLAIMS,SUCCESS,,{9100 + d}"
        )
    rows.append(
        f"01b0-aa,{Z(t - D(minutes=5))},{Z(t - D(minutes=5))},SVC_LOADER,LOADER_RL,LOAD_CLAIMS,FAILED,\"SQL access control error: Insufficient privileges to operate on table 'CLAIMS_RAW'\",0"
    )
    rows.append(
        f"01b0-ab,{Z(t - D(minutes=2))},{Z(t - D(minutes=2))},SVC_LOADER,LOADER_RL,LOAD_CLAIMS,FAILED,\"SQL access control error: Insufficient privileges to operate on table 'CLAIMS_RAW'\",0"
    )
    bundle(
        "tg_revoked_grant",
        {"verdict": "incident", "cause": ["REVOKE SELECT"], "class": "Authentication and permissions"},
        {
            "alert.txt": "Task LOAD_CLAIMS failed twice, last at 2026-11-17 02:05 UTC. Claims dashboard will be stale.",
            "query_history.csv": "\n".join(rows) + "\n",
            "access_changes.csv": f"EVENT_TIMESTAMP,USER_NAME,QUERY_TEXT\n{Z(t - D(hours=9))},SEC_ADMIN,REVOKE SELECT ON TABLE CLAIMS_RAW FROM ROLE LOADER_RL\n{Z(t - D(hours=30))},SEC_ADMIN,GRANT USAGE ON SCHEMA HR TO ROLE PEOPLE_RL\n",
        },
    )
    # 4. A cutoff moved for one region only: a wide CSV of metrics with one column per region as rows.
    t = T("2026-12-08T17:00:00")
    bad = T("2026-12-08T12:00:00")
    lines = ["time,region,first_attempt_rate"]
    for k, region in enumerate(("north", "south", "west")):
        for at, v in series(t - D(days=12), 12 * 24 + 1, 0.93, 0.01, 40 + k, bad if region == "west" else None, 0.78):
            lines.append(f"{Z(at)},{region},{v:.4f}")
    bundle(
        "tg_regional_config",
        {"verdict": "incident", "cause": ["cutoff"], "class": "Infrastructure and configuration"},
        {
            "grafana_alert.json": {
                "title": "[FIRING:1] First attempt rate",
                "state": "alerting",
                "alerts": [
                    {
                        "status": "firing",
                        "labels": {"alertname": "first_attempt_rate low", "region": "west"},
                        "annotations": {"summary": "first_attempt_rate for west is below 0.85"},
                        "startsAt": Z(t),
                    }
                ],
            },
            "first_attempt_rate.csv": "\n".join(lines) + "\n",
            "feature_flags_audit.json": {
                "items": [
                    {
                        "date": Z(bad - D(minutes=25)),
                        "name": "route-planner",
                        "description": "changed cutoff_hour from 14 to 18",
                        "scope": ["west"],
                        "member": "dispatch-lead",
                    },
                    {
                        "date": Z(bad - D(hours=6)),
                        "name": "driver-app",
                        "description": "turned dark_mode on",
                        "scope": ["north", "south", "west"],
                        "member": "ui-team",
                    },
                ]
            },
        },
    )
    # 5. A library upgrade. Prefect-like flow runs, requirements change on GitHub.
    t = T("2026-11-12T05:30:00")
    runs = [
        {
            "id": f"r{d}",
            "flow_name": "forecast-volumes",
            "state_name": "Completed",
            "start_time": Z(t - D(days=d)),
            "end_time": Z(t - D(days=d) + D(minutes=6)),
            "state_message": None,
        }
        for d in range(8, 0, -1)
    ]
    runs += [
        {
            "id": "r0",
            "flow_name": "forecast-volumes",
            "state_name": "Failed",
            "start_time": Z(t - D(minutes=8)),
            "end_time": Z(t - D(minutes=7)),
            "state_message": "Flow run encountered an exception. AttributeError: 'DataFrame' object has no attribute 'append' (pandas 2.2.3)",
        }
    ]
    bundle(
        "tg_library_upgrade",
        {"verdict": "incident", "cause": ["8e71f3c"], "class": "Application code"},
        {
            "notification.json": {
                "subject": "Flow run failed",
                "flow_name": "forecast-volumes",
                "state_name": "Failed",
                "timestamp": Z(t - D(minutes=6)),
            },
            "flow_runs.json": runs,
            "github_commits.json": [
                commit(
                    "8e71f3c0b1a29384756f0e1d2c3b4a5968778695",
                    "2026-11-11T14:20:00Z",
                    "dependabot",
                    "Bump pandas from 1.5.3 to 2.2.3",
                    [
                        (
                            "flows/forecast_volumes/requirements.txt",
                            "@@ -1,3 +1,3 @@\n numpy==1.26.4\n-pandas==1.5.3\n+pandas==2.2.3\n",
                        )
                    ],
                ),
                commit(
                    "aa00bb11cc22dd33ee44ff5566778899aabbccdd",
                    "2026-11-11T15:02:00Z",
                    "ines",
                    "Update team page",
                    [("site/team.md", "@@ -1 +1 @@\n-3 people\n+4 people\n")],
                ),
            ],
        },
    )
    # 6. The partner's file came late: nothing failed at the time, the load found no rows.
    t = T("2026-10-08T04:10:00")
    lines = []
    for d in range(7, -1, -1):
        day = t - D(days=d)
        late = d == 0
        lines.append(f"{Z(day - D(minutes=70))} INFO sftp-watcher waiting for customs_feed_{day:%Y%m%d}.csv")
        if late:
            lines.append(
                f"{Z(day - D(minutes=40))} WARN sftp-watcher customs_feed_{day:%Y%m%d}.csv not received after 30 min, partner upload is late"
            )
        else:
            lines.append(f"{Z(day - D(minutes=66))} INFO sftp-watcher received customs_feed_{day:%Y%m%d}.csv size=48{d}21")
        lines.append(
            f"{Z(day - D(minutes=10))} {'ERROR' if late else 'INFO'} customs-loader {'loaded 0 rows, expected at least 15000' if late else f'loaded 19{d}40 rows'}"
        )
    bundle(
        "tg_late_partner_file",
        {"verdict": "incident", "cause": ["not received"], "class": "Data source"},
        {
            "alert.json": {
                "alert": "customs table empty",
                "job": "customs-loader",
                "message": "customs-loader failed the row count check",
                "fired_at": Z(t),
            },
            "combined.log": "\n".join(lines) + "\n",
            "deps.yaml": "sftp-watcher:\n  downstream: [customs-loader]\nedges:\n  - {from: sftp-watcher, to: customs-loader}\n",
        },
    )
    # 7. The disk is full. No change is recorded; the reason is in the database's own log.
    t = T("2026-11-27T13:00:00")
    log = [
        f"{(t - D(hours=60 - 2 * i)).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]} UTC [412] LOG:  checkpoint complete: wrote {900 + i} buffers"
        for i in range(29)
    ]
    log += [
        f'{(t - D(minutes=22 - 4 * i)).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]} UTC [{880 + i}] ERROR:  could not extend file "base/16402/88123": No space left on device'
        for i in range(5)
    ]
    bundle(
        "tg_disk_full",
        {"verdict": "incident", "cause": ["No space left"], "class": "Infrastructure"},
        {
            "pagerduty.json": {
                "event": {
                    "event_type": "incident.triggered",
                    "occurred_at": Z(t),
                    "data": {
                        "type": "incident",
                        "title": "tracking-db write errors",
                        "service": {"summary": "tracking-db"},
                        "urgency": "high",
                    },
                }
            },
            "tracking-db.log": "\n".join(log) + "\n",
        },
    )
    # 8. Terraform shortens an acknowledgement deadline; messages are delivered twice. Only a metric shows it.
    t = T("2026-11-19T21:00:00")
    bad = T("2026-11-19T17:00:00")
    pts = series(t - D(days=13), 13 * 24 + 1, 1.0, 0.02, 55, bad, 1.9)
    ts = {
        "metric": {"type": "custom.googleapis.com/deliveries_per_message"},
        "resource": {"type": "pubsub_subscription", "labels": {"subscription_id": "pod-events-sub"}},
        "points": [
            {"interval": {"startTime": Z(a), "endTime": Z(a)}, "value": {"doubleValue": round(v, 4)}} for a, v in reversed(pts)
        ],
    }
    bundle(
        "tg_ack_deadline",
        {"verdict": "incident", "cause": ["ack_deadline_seconds"], "class": "Infrastructure and configuration"},
        {
            "alert.json": {
                "incident": {
                    "incident_id": "0.ack",
                    "policy_name": "Duplicate deliveries",
                    "condition_name": "deliveries_per_message above 1.5",
                    "metric": {"type": "custom.googleapis.com/deliveries_per_message", "displayName": "deliveries_per_message"},
                    "resource": {"type": "pubsub_subscription", "labels": {"subscription_id": "pod-events-sub"}},
                    "observed_value": "1.88",
                    "threshold_value": "1.5",
                    "started_at": int(t.timestamp()),
                    "state": "open",
                    "summary": "deliveries_per_message is above the threshold",
                }
            },
            "time_series.json": {"timeSeries": [ts]},
            "terraform_apply.json": {
                "format_version": "1.2",
                "terraform_version": "1.9.5",
                "timestamp": Z(bad - D(minutes=20)),
                "resource_changes": [
                    {
                        "address": "google_pubsub_subscription.pod_events",
                        "type": "google_pubsub_subscription",
                        "name": "pod_events",
                        "change": {
                            "actions": ["update"],
                            "before": {"name": "pod-events-sub", "ack_deadline_seconds": 60},
                            "after": {"name": "pod-events-sub", "ack_deadline_seconds": 10},
                        },
                    },
                    {
                        "address": "google_storage_bucket.tmp",
                        "type": "google_storage_bucket",
                        "name": "tmp",
                        "change": {"actions": ["no-op"], "before": {"name": "tmp"}, "after": {"name": "tmp"}},
                    },
                ],
            },
        },
    )
    # 9. Planned work: the alert falls inside a maintenance window for the same service.
    t = T("2026-11-22T01:30:00")
    bundle(
        "tg_planned_work",
        {"verdict": "false_alarm", "cause": [], "class": "False alarm"},
        {
            "alert.json": {
                "alertname": "TargetDown",
                "service": "label-printer-api",
                "status": "firing",
                "startsAt": Z(t),
                "description": "label-printer-api is not answering health checks",
            },
            "app.jsonl": jsonl(
                [
                    {
                        "timestamp": Z(t - D(minutes=20 - i)),
                        "severity": "ERROR",
                        "service": "label-printer-api",
                        "message": "connection refused by backend",
                    }
                    for i in range(18)
                ]
            ),
            "maintenance_calendar.csv": f"start,end,service,reason\n{Z(t - D(minutes=30))},{Z(t + D(hours=2))},label-printer-api,Database upgrade agreed with all hubs\n",
        },
    )
    # 10. Sundays are quiet: the count is far below the usual hour, but the same as on every Sunday.
    t = T("2026-11-29T11:00:00")
    rng, pts = random.Random(77), []
    for h in range(35 * 24 + 1):
        at = t - D(days=35) + D(hours=h)
        pts.append([int(at.timestamp()), f"{(340 if at.weekday() == 6 else 1900) * (1 + rng.gauss(0, 0.03)):.1f}"])
    bundle(
        "tg_quiet_sunday",
        {"verdict": "false_alarm", "cause": [], "class": "False alarm"},
        {
            "alertmanager.json": {
                "alerts": [
                    {
                        "status": "firing",
                        "labels": {"alertname": "PickupsLow", "service": "pickup-api"},
                        "annotations": {"summary": "pickups_per_hour is below 1000"},
                        "startsAt": Z(t),
                    }
                ]
            },
            "query_range.json": {
                "status": "success",
                "data": {
                    "resultType": "matrix",
                    "result": [{"metric": {"__name__": "pickups_per_hour", "service": "pickup-api"}, "values": pts}],
                },
            },
            "commits.json": [
                commit(
                    "12ab34cd56ef7890a1b2c3d4e5f60718293a4b5c",
                    "2026-11-27T09:00:00Z",
                    "sam",
                    "pickup-api: rename variable",
                    [("services/pickup_api/app.py", "@@ -1 +1 @@\n-x = 1\n+count = 1\n")],
                )
            ],
        },
    )
    # 11. The only recorded change came after the failure, so no cause can be named.
    t = T("2026-10-14T12:00:00")
    bundle(
        "tg_change_too_late",
        {"verdict": "unknown", "cause": [], "class": "Missing evidence"},
        {
            "signal.json": {
                "type": "job_failure",
                "job": "hub-capacity-report",
                "status": "failed",
                "timestamp": Z(t),
                "error": "exit status 1",
            },
            "commits.json": [
                commit(
                    "99887766554433221100ffeeddccbbaa99887766",
                    Z(t + D(minutes=45)),
                    "ravi",
                    "hub-capacity-report: add more logging",
                    [("jobs/hub_capacity_report/main.py", "@@ -1 +1,2 @@\n+log.info('start')\n")],
                )
            ],
        },
    )
    # 12. A secret was rotated and one client was missed. Vault audit lines; a louder job is unrelated.
    t = T("2026-12-01T08:40:00")
    logs = [
        {
            "time": Z(t - D(hours=45 - i)),
            "level": "info",
            "logger": "carrier-sync",
            "msg": f"synced {300 + i} bookings, job completed successfully",
        }
        for i in range(44)
    ]
    logs += [
        {
            "time": Z(t - D(minutes=28 - 4 * i)),
            "level": "error",
            "logger": "carrier-sync",
            "msg": "token request rejected: 401 invalid_client for client_id=carrier_portal_v2",
        }
        for i in range(7)
    ]
    logs += [
        {
            "time": Z(t - D(minutes=15 * i)),
            "level": "error",
            "logger": "push-notifier",
            "msg": f"device token {7000 + i} not registered",
        }
        for i in range(150)
    ]
    bundle(
        "tg_rotated_secret",
        {"verdict": "incident", "cause": ["rotate"], "class": "Authentication and permissions"},
        {
            "alert.json": {
                "alert": "carrier-sync failing",
                "service": "carrier-sync",
                "severity": "critical",
                "fired_at": Z(t),
                "description": "carrier-sync has not synced bookings for 30 minutes",
            },
            "logs.ndjson": jsonl(sorted(logs, key=lambda r: r["time"])),
            "vault_audit.jsonl": jsonl(
                [
                    {
                        "time": Z(t - D(minutes=33)),
                        "type": "response",
                        "auth": {"display_name": "sec-bot"},
                        "request": {"operation": "update", "path": "oauth/clients/carrier_portal_v2/rotate"},
                    },
                    {
                        "time": Z(t - D(hours=8)),
                        "type": "response",
                        "auth": {"display_name": "ci"},
                        "request": {"operation": "read", "path": "kv/data/label-printer"},
                    },
                ]
            ),
        },
    )


if __name__ == "__main__":
    kit.build = build
    kit.write()
