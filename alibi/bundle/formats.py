"""Recognise the export formats of common data-platform tools and rewrite them as the loader's plain records.

Each recogniser looks at the shape of the data (its keys), never at file names or values, and yields
``(kind, record, original)``. ``kind`` is one of the loader's own kinds, ``record`` uses the loader's own field names
and ``original`` is what the evidence store keeps, so a citation always shows what the tool really wrote.
Nothing here executes bundle content: workflow files are only parsed.
"""

from __future__ import annotations

import ast
import re
from typing import Any

from alibi.bundle import exports

Record = dict[str, Any]
Item = tuple[str, Record, Any]

_WRITE_METHOD = re.compile(
    r"(?i)(^|[._/])(set|update|create|insert|delete|patch|add|remove|replace|disable|enable|destroy|modify|put|attach|detach|"
    r"grant|revoke)[a-z]*$|setiampolicy|(^|[._])(set|update|create|insert|delete|patch|remove|disable|modify)[A-Z]\w*$"
)
_BAD_STATE = ("fail", "error", "timeout", "killed", "abort")
_LAST_SEGMENT = re.compile(r"[^/]+$")


def recognise(obj: Any, records: list[tuple[Record, int | None]]) -> tuple[str, list[tuple[str, Record, Any, int | None]]] | None:
    """Return (format name, items) when the content has the shape of a known export, else None."""
    if isinstance(obj, dict):
        for name, shape in _WHOLE_FILE:
            items = shape(obj)
            if items is not None:
                return name, [(kind, rec, orig, None) for kind, rec, orig in items]
    firing = [rec for rec, _ in records if _is_firing_alert(rec)]
    if firing and len(firing) == len(records):
        return "Alertmanager alerts", [(kind, rec, orig, None) for kind, rec, orig in _alert_list(firing)]
    if records and all(exports.is_admin_action(rec) for rec, _ in records):
        return "admin audit trail", exports.admin_actions(records)
    talk = exports.chat([rec for rec, _ in records])
    if talk is not None:
        return "chat export", [("signal", talk, records[0][0], None)]
    for name, matches, convert in _PER_RECORD:
        hits = [(rec, line) for rec, line in records if matches(rec)]
        if hits and len(hits) * 2 >= len(records):
            return name, [(kind, out, orig, line) for rec, line in hits for kind, out, orig in convert(rec)]
    return None


# --- helpers --------------------------------------------------------------------------------------------------


def _d(value: Any) -> Record:
    return value if isinstance(value, dict) else {}


def _dicts(value: Any) -> list[Record]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _first(source: Record, *names: str) -> Any:
    return next((source[n] for n in names if source.get(n) not in (None, "")), None)


def _tail(value: Any) -> str | None:
    """The last part of a resource path: projects/p/datasets/d/tables/t -> t."""
    m = _LAST_SEGMENT.search(str(value or "").rstrip("/"))
    return m.group(0) if m else None


def _compact(record: Record) -> Record:
    return {k: v for k, v in record.items() if v not in (None, "", [], {})}


# --- alerts ---------------------------------------------------------------------------------------------------

_LABELS = ("job", "job_name", "dag_id", "task_id", "workflow", "pipeline", "table", "table_id", "service", "service_name", "app")
_LABELS += ("deployment", "container", "container_name", "subscription_id", "topic_id", "function_name", "component", "instance")


PLACE_LABELS = ("segment", "hub", "region", "site", "partition", "tenant")


def component_from_labels(*sources: Record) -> str | None:
    for source in sources:
        found = _first(source, *_LABELS)
        if found is not None:
            return _tail(found)
    return None


def _cloud_monitoring(obj: Record) -> list[Item] | None:
    inc = _d(obj.get("incident"))
    if not inc or not ({"policy_name", "condition_name", "incident_id"} & set(inc)):
        return None
    labels = _d(_d(inc.get("resource")).get("labels")), _d(_d(inc.get("metric")).get("labels"))
    rec = {
        "name": _first(inc, "policy_name", "condition_name"),
        "message": " ".join(str(inc[k]) for k in ("condition_name", "summary") if inc.get(k)),
        "observed_at": _first(inc, "started_at", "startedAt"),
        "component": component_from_labels(*labels) or _tail(inc.get("resource_name")),
        "metric": _d(inc.get("metric")).get("displayName") or _d(inc.get("metric")).get("type"),
        "value": inc.get("observed_value"),
        "threshold": inc.get("threshold_value"),
    }
    return [("signal", _compact(rec), obj)]


def _alertmanager(obj: Record) -> list[Item] | None:
    alerts = _dicts(obj.get("alerts"))
    if not alerts or not any("labels" in a and ("startsAt" in a or "annotations" in a) for a in alerts):
        return None
    out: list[Item] = []
    # The most severe alert of a group is the one to investigate; among equals, the first.
    for a in sorted(alerts, key=lambda a: (_severity(a), str(a.get("startsAt") or "9"))):
        labels, notes = _d(a.get("labels")), _d(a.get("annotations"))
        rec = _compact(
            {
                "name": labels.get("alertname"),
                "message": " ".join(str(notes[k]) for k in ("summary", "description", "message") if notes.get(k)),
                "observed_at": a.get("startsAt"),
                "component": component_from_labels(labels),
                "severity": labels.get("severity"),
                "segment": next((labels[k] for k in PLACE_LABELS if labels.get(k)), None),
            }
        )
        out.append(("signal" if not out else "alerts", rec | {"fired_at": a.get("startsAt")}, a))
    return out


def _severity(alert: Record) -> int:
    word = str(_d(alert.get("labels")).get("severity") or "").lower()
    return next((i for i, w in enumerate(("critical", "page", "high", "error", "warn", "info")) if w in word), 3)


def _is_firing_alert(r: Record) -> bool:
    return isinstance(r.get("labels"), dict) and "startsAt" in r


def _alert_list(rows: list[Record]) -> list[Item]:
    """What the Alertmanager API returns: a bare list. An alert that is silenced or over is not the one to investigate."""
    rows = sorted(rows, key=lambda r: (_d(r.get("status")).get("state") == "suppressed", _is_over(r)))
    items = _alertmanager({"alerts": rows}) or []
    first = rows[0]
    return [("signal" if orig is first else "alerts", rec, orig) for _, rec, orig in items]


def _is_over(r: Record) -> bool:
    end = str(r.get("endsAt") or "")
    return bool(end) and not end.startswith("0001") and str(r.get("updatedAt") or "") >= end


def _is_monitor_event(r: Record) -> bool:
    return "date_happened" in r and "title" in r


def _monitor_event(r: Record) -> list[Item]:
    tags = dict(t.split(":", 1) for t in r.get("tags") or [] if isinstance(t, str) and ":" in t)
    rec = {
        "name": r.get("title"),
        "message": r.get("text"),
        "fired_at": r.get("date_happened"),
        "severity": r.get("alert_type"),
        "component": component_from_labels(tags) or tags.get("host"),
    }
    return [("alerts", _compact(rec), r)]


# --- metrics --------------------------------------------------------------------------------------------------


def _prometheus_range(obj: Record) -> list[Item] | None:
    series = _dicts(_d(obj.get("data")).get("result"))
    if not series or not any("metric" in s and ("values" in s or "value" in s) for s in series):
        return None
    out: list[Item] = []
    for s in series:
        labels = _d(s.get("metric"))
        name = labels.get("__name__") or _d(obj.get("query")).get("expr") or obj.get("query") or "value"
        points = s.get("values") or ([s["value"]] if s.get("value") else [])
        extra = {k: labels[k] for k in ("hub", "region", "zone", "partition", "segment", "site") if labels.get(k)}
        for p in points:
            if isinstance(p, list | tuple) and len(p) == 2:
                rec = {"ts": p[0], "metric": str(name), "value": p[1], "component": component_from_labels(labels)}
                rec["segment"] = next(iter(extra.values()), None)
                out.append(("metrics", _compact(rec), {"metric": labels, "value": p}))
    return out


def _cloud_time_series(obj: Record) -> list[Item] | None:
    series = _dicts(obj.get("timeSeries"))
    if not series or not any("points" in s for s in series):
        return None
    out: list[Item] = []
    for s in series:
        metric, labels = _d(s.get("metric")), _d(_d(s.get("resource")).get("labels"))
        for p in _dicts(s.get("points")):
            value = next((v for v in _d(p.get("value")).values() if not isinstance(v, dict | list)), None)
            rec = {
                "ts": _first(_d(p.get("interval")), "endTime", "startTime"),
                "metric": _tail(metric.get("type")),
                "value": value,
                "component": component_from_labels(_d(metric.get("labels")), labels),
                "segment": _first(labels, "region", "zone", "location"),
            }
            out.append(("metrics", _compact(rec), {"metric": metric, "resource": labels, "point": p}))
    return out


# --- workflow runs and lineage --------------------------------------------------------------------------------


def _airflow_runs(obj: Record) -> list[Item] | None:
    rows = _dicts(obj.get("task_instances")) or _dicts(obj.get("dag_runs"))
    if not rows:
        return None
    return [("runs", _airflow_run(r), r) for r in rows]


def _airflow_run(r: Record) -> Record:
    return _compact(
        {
            "job": r.get("task_id") or r.get("dag_id"),
            "started_at": _first(r, "start_date", "execution_date", "logical_date"),
            "ended_at": r.get("end_date"),
            "status": r.get("state"),
            "error": _first(r, "note", "error"),
        }
    )


def dbt_name(unique_id: Any) -> str:
    """model.project.orders -> orders; test.project.not_null_orders_id.ab12cd -> not_null_orders_id."""
    parts = str(unique_id).split(".")
    if len(parts) >= 4 and parts[0] == "test":
        return parts[2]
    return parts[-1] if len(parts) >= 3 else str(unique_id)


def _dbt_results(obj: Record) -> list[Item] | None:
    rows = [r for r in _dicts(obj.get("results")) if r.get("unique_id")]
    if not rows:
        return None
    generated = _d(obj.get("metadata")).get("generated_at")
    out: list[Item] = []
    for r in rows:
        timing = _dicts(r.get("timing"))
        start = _first(timing[0], "started_at") if timing else None
        bad = str(r.get("status", "")).lower() in ("error", "fail", "runtime error")
        message = str(r.get("message") or "")
        run = {
            "job": dbt_name(r["unique_id"]),
            "started_at": start or generated,
            "ended_at": _first(timing[-1], "completed_at") if timing else None,
            "status": "failed" if bad else r.get("status"),
            "error": message if bad else None,
            "rows": _d(r.get("adapter_response")).get("rows_affected"),
        }
        out.append(("runs", _compact(run), r))
        if bad:
            line = {"ts": start or generated, "level": "ERROR", "component": run["job"], "message": message or "failed"}
            out.append(("logs", _compact(line), r))
    return out


def _dbt_manifest(obj: Record) -> list[Item] | None:
    children, parents = _d(obj.get("child_map")), _d(obj.get("parent_map"))
    edges = [(u, d) for u, ds in children.items() if isinstance(ds, list) for d in ds]
    edges += [(u, d) for d, us in parents.items() if isinstance(us, list) for u in us]
    for uid, node in _d(obj.get("nodes")).items():
        ups = _d(_d(node).get("depends_on")).get("nodes")
        edges += [(u, uid) for u in ups] if isinstance(ups, list) else []
    if not edges or not ({"child_map", "parent_map", "nodes"} & set(obj)):
        return None
    seen = dict.fromkeys((dbt_name(u), dbt_name(d)) for u, d in edges)
    return [("lineage", {"from": u, "to": d}, {"upstream": u, "downstream": d}) for u, d in seen]


def _bigquery_table(ref: Any) -> str | None:
    if isinstance(ref, dict):
        return _first(ref, "table_id", "tableId")
    return str(ref).replace("`", "").split(".")[-1] if ref else None


def _is_query_job(r: Record) -> bool:
    flat = "job_id" in r and ("destination_table" in r or "error_result" in r or "statement_type" in r)
    return flat or ("jobReference" in r and "status" in r)


def _query_job(r: Record) -> list[Item]:
    if "jobReference" in r:
        status, stats, conf = _d(r.get("status")), _d(r.get("statistics")), _d(r.get("configuration"))
        work = next((v for v in conf.values() if isinstance(v, dict) and "destinationTable" in v), {})
        err, dest = status.get("errorResult"), work.get("destinationTable")
        refs, start, end = _d(stats.get("query")).get("referencedTables"), stats.get("startTime"), stats.get("endTime")
        name = _d(r["jobReference"]).get("jobId")
    else:
        err, dest, refs = r.get("error_result"), r.get("destination_table"), r.get("referenced_tables")
        start, end, name = _first(r, "start_time", "creation_time"), r.get("end_time"), r.get("job_id")
    error = _d(err).get("message") or (err if isinstance(err, str) else None)
    table = _bigquery_table(dest)
    job = table or str(name)
    out: list[Item] = [
        (
            "runs",
            _compact(
                {"job": job, "started_at": start, "ended_at": end, "status": "failed" if error else "success", "error": error}
            ),
            r,
        )
    ]
    if error:
        out.append(("logs", _compact({"ts": start, "level": "ERROR", "component": job, "message": error}), r))
    for ref in refs if isinstance(refs, list) else []:
        up = _bigquery_table(ref)
        if up and table:
            out.append(("lineage", {"from": up, "to": table}, r))
    return out


def _is_openlineage(r: Record) -> bool:
    return "eventType" in r and "job" in r and ("inputs" in r or "outputs" in r)


def _openlineage(r: Record) -> list[Item]:
    job = str(_d(r.get("job")).get("name") or "job")
    out: list[Item] = [("lineage", {"from": i.get("name"), "to": job}, r) for i in _dicts(r.get("inputs")) if i.get("name")]
    out += [("lineage", {"from": job, "to": o.get("name")}, r) for o in _dicts(r.get("outputs")) if o.get("name")]
    state = str(r["eventType"]).lower()
    if state in ("complete", "fail", "abort"):
        message = _d(_d(_d(r.get("run")).get("facets")).get("errorMessage")).get("message")
        rec = {"job": job, "started_at": r.get("eventTime"), "status": "success" if state == "complete" else "failed"}
        out.append(("runs", _compact(rec | {"error": message}), r))
    return out


# --- logs, audit logs and events ------------------------------------------------------------------------------


def _is_log_entry(r: Record) -> bool:
    return any(k in r for k in ("textPayload", "jsonPayload", "protoPayload"))


def _log_entry(r: Record) -> list[Item]:
    labels, resource = _d(r.get("labels")), _d(_d(r.get("resource")).get("labels"))
    task = _first(labels, "task-id", "task_id", "workflow", "dag_id")
    ts = _first(r, "timestamp", "receiveTimestamp")
    proto = _d(r.get("protoPayload"))
    if proto:
        return _audit_entry(r, proto, ts, component_from_labels(labels, resource))
    payload = _d(r.get("jsonPayload"))
    message = r.get("textPayload") or _first(payload, "message", "msg", "error", "event") or (str(payload) if payload else "")
    component = task or component_from_labels(labels, payload, resource) or _tail(r.get("logName"))
    rec = {"ts": ts, "level": r.get("severity") or "INFO", "component": component, "message": message}
    return [("logs", _compact(rec), r)]


def _audit_entry(r: Record, proto: Record, ts: Any, component: str | None) -> list[Item]:
    method = str(proto.get("methodName") or "")
    resource = proto.get("resourceName")
    status = _d(proto.get("status"))
    actor = _d(proto.get("authenticationInfo")).get("principalEmail")
    if status.get("code") not in (None, 0) or (status.get("message") and str(r.get("severity")).upper() == "ERROR"):
        text = f"{method} on {resource} by {actor}: {status.get('message') or 'refused'}"
        return [("logs", _compact({"ts": ts, "level": "ERROR", "component": _tail(resource) or component, "message": text}), r)]
    if not _WRITE_METHOD.search(method):
        text = f"{method} on {resource} by {actor}"
        return [("logs", _compact({"ts": ts, "level": "INFO", "component": _tail(resource) or component, "message": text}), r)]
    detail = _policy_changes(proto) or _short(_first(proto, "request", "serviceData", "metadata"))
    kind = "permission" if "iam" in method.lower() or "policy" in method.lower() or "role" in method.lower() else "infra"
    rec = {
        "id": r.get("insertId") or f"{method.rsplit('.', 1)[-1]}@{ts}",
        "ts": ts,
        "kind": kind,
        "component": _tail(resource) or component,
        "summary": f"{method} on {resource}" + (f": {detail}" if detail else ""),
        "author": actor,
    }
    return [("changes", _compact(rec), r)]


def _is_cloud_api_call(r: Record) -> bool:
    return "eventSource" in r and "eventName" in r


def _cloud_api_call(r: Record) -> list[Item]:
    """One line of an API audit trail. A write is a change, a refusal is an error, and reading is neither."""
    who = _d(r.get("userIdentity"))
    actor = _first(who, "userName", "arn", "principalId", "type")
    asked = _d(r.get("requestParameters"))
    names = [str(v) for v in asked.values() if isinstance(v, str | int)]
    text = f"{r.get('eventName')} on {str(r.get('eventSource')).split('.')[0]}: {' '.join(names)[:300]} by {_tail(actor)}"
    if r.get("userAgent"):
        text += f" ({str(r['userAgent'])[:60]})"
    where = _tail(_first(asked, "bucketName", "tableName", "functionName", "roleName", "dBInstanceIdentifier", "name"))
    rec = {"ts": r.get("eventTime"), "component": where or _tail(actor)}
    if r.get("errorCode"):
        text += f": {r['errorCode']} {r.get('errorMessage') or ''}".rstrip()
        return [("logs", _compact(rec | {"level": "ERROR", "message": text}), r)]
    if r.get("readOnly") in (True, "true"):
        return [("logs", _compact(rec | {"level": "INFO", "message": text}), r)]
    kind = "permission" if "iam" in str(r["eventSource"]) else "data" if names and "Object" in str(r["eventName"]) else "infra"
    return [("changes", _compact(rec | {"id": r.get("eventID"), "kind": kind, "summary": text, "author": _tail(actor)}), r)]


def _is_schema_version(r: Record) -> bool:
    return "subject" in r and "schema" in r and "version" in r


def _schema_version(r: Record) -> list[Item]:
    schema = r["schema"] if isinstance(r["schema"], str) else str(r["schema"])
    rec = {
        "id": r.get("id") or f"{r['subject']}@{r['version']}",
        "ts": next((v for k, v in r.items() if re.search(r"(?i)(at|time|date|timestamp)$", str(k)) and v), None),
        "kind": "schema",
        "component": r["subject"],
        "summary": f"schema {r['subject']} version {r['version']}: {schema}"[:1500],
        "author": next((v for k, v in r.items() if str(k).lower().endswith("by")), None),
    }
    return [("changes", _compact(rec), r)]


def _policy_changes(proto: Record) -> str:
    """Role bindings that an audit entry added or removed, wherever the entry keeps them."""
    out = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("action") and node.get("role"):
                out.append(f"{node['action']} {node['role']} for {node.get('member')}")
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(proto)
    return "; ".join(dict.fromkeys(out))


def _short(value: Any) -> str:
    return "" if value in (None, "", {}, []) else str(value)[:400]


def _is_cluster_event(r: Record) -> bool:
    return "involvedObject" in r and "reason" in r


def _cluster_events(obj: Record) -> list[Item] | None:
    rows = [r for r in _dicts(obj.get("items")) if _is_cluster_event(r)]
    return [item for r in rows for item in _cluster_event(r)] if rows else None


def _cluster_event(r: Record) -> list[Item]:
    name = str(_d(r.get("involvedObject")).get("name") or "")
    # A pod is named after its owner plus random suffixes: api-7d9f8b6c5d-x2x9z -> api
    owner = re.sub(r"(-[a-f0-9]{6,10})?-[a-z0-9]{5}$", "", name) if _d(r["involvedObject"]).get("kind") == "Pod" else name
    text = f"{r.get('reason')}: {r.get('message') or ''}".strip()
    severe = re.search(r"(?i)oom|kill|fail|backoff|evict|unhealthy|error", text) is not None
    level = "ERROR" if r.get("type") == "Warning" and severe else "WARN" if r.get("type") == "Warning" else "INFO"
    ts = _first(r, "lastTimestamp", "eventTime", "firstTimestamp")
    return [("logs", _compact({"ts": ts, "level": level, "component": owner, "message": text}), r)]


def _status_page(obj: Record) -> list[Item] | None:
    rows = _dicts(obj.get("incidents"))
    if not rows or not any("incident_updates" in r or "impact" in r or "started_at" in r for r in rows):
        return None
    page = _d(obj.get("page")).get("name")
    out: list[Item] = []
    for r in rows:
        parts = [str(c.get("name")) for c in _dicts(r.get("components"))]
        updates = " ".join(str(u.get("body") or "") for u in _dicts(r.get("incident_updates")))
        rec = {
            "id": r.get("id"),
            "ts": _first(r, "started_at", "created_at"),
            "end": r.get("resolved_at"),
            "service": page or (parts[0] if parts else None),
            "component": parts[0] if parts else None,
            "status": _first(r, "impact", "status"),
            "summary": f"{r.get('name') or ''}. {updates}".strip(". ")[:500],
        }
        out.append(("events", _compact(rec), r))
    return out


# --- changes --------------------------------------------------------------------------------------------------


def _is_hosted_commit(r: Record) -> bool:
    return isinstance(r.get("commit"), dict) and ("sha" in r or "files" in r)


def _hosted_commit(r: Record) -> list[Item]:
    commit, files = _d(r["commit"]), _dicts(r.get("files"))
    who = _d(commit.get("committer")) or _d(commit.get("author"))
    patches = [
        f"diff --git a/{f.get('filename')} b/{f.get('filename')}\n--- a/{f.get('filename')}\n+++ b/{f.get('filename')}\n{f['patch']}\n"
        for f in files
        if f.get("patch")
    ]
    rec = {
        "id": r.get("sha"),
        "ts": who.get("date"),
        "kind": "commit",
        "summary": " ".join(str(commit.get("message") or "").split()),
        "author": _d(commit.get("author")).get("name"),
        "files": [f.get("filename") for f in files if f.get("filename")],
        "diff": "".join(patches),
    }
    return [("changes", _compact(rec), r)]


def _infra_plan(obj: Record) -> list[Item] | None:
    rows = _dicts(obj.get("resource_changes"))
    if not rows:
        return None
    out: list[Item] = []
    for r in rows:
        change = _d(r.get("change"))
        actions = [str(a) for a in change.get("actions") or [] if a not in ("no-op", "read")]
        if not actions:
            continue
        before, after = _d(change.get("before")), _d(change.get("after"))
        moved = [k for k in {**before, **after} if before.get(k) != after.get(k)]
        rec = {
            "id": r.get("address"),
            "ts": _first(obj, "timestamp", "applied_at"),
            "kind": "infra",
            "component": _first(after or before, "name") or r.get("name"),
            "summary": f"{'/'.join(actions)} {r.get('address')}: "
            + "; ".join(f"{k} {before.get(k)} -> {after.get(k)}" for k in moved[:6]),
            "before": before.get(moved[0]) if len(moved) == 1 else None,
            "after": after.get(moved[0]) if len(moved) == 1 else None,
        }
        out.append(("changes", _compact(rec), r))
    return out


_RESOURCE = re.compile(r"^\s*# (\S+) (?:will be|must be|has been) (.{3,60}?)\s*$")
_ATTRIBUTE = re.compile(r"^\s*([~+-])(?:/[+-])?\s+(\"?[\w.\-/]+\"?)\s*=\s*(.+?)\s*$")


def infra_output(text: str) -> list[tuple[Record, int, int]]:
    """Resources that a Terraform plan or apply output says it changes, with their first and last line."""
    lines = text.splitlines()
    starts = [(i, m) for i, ln in enumerate(lines) if (m := _RESOURCE.match(ln))]
    out = []
    for n, (i, m) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        moved, last = [], i
        for j in range(i + 1, end):
            if lines[j].startswith("Plan:") or lines[j].startswith("Apply complete"):
                break
            a = _ATTRIBUTE.match(lines[j])
            if a and "->" in a.group(3):
                moved.append(f"{a.group(2)} {a.group(3)}".replace('"', ""))
            last = j if lines[j].strip() else last
        rec = {
            "id": m.group(1),
            "kind": "infra",
            "component": _component_of_address(m.group(1)),
            "summary": f"{m.group(1)} {m.group(2)}" + (f": {'; '.join(moved[:8])}" if moved else ""),
        }
        if len(moved) == 1 and " -> " in moved[0]:
            before, after = moved[0].split(" -> ", 1)
            rec |= {"before": before.split(" ", 1)[-1], "after": after}
        out.append((rec, i + 1, last + 1))
    return out


def _component_of_address(address: str) -> str:
    key = re.search(r"\[\"?([^\"\]]+)\"?\]", address)
    return key.group(1) if key else address.rsplit(".", 1)[-1]


# --- tickets --------------------------------------------------------------------------------------------------


def _ticket(obj: Record) -> list[Item] | None:
    fields = _d(obj.get("fields"))
    if not fields or not (fields.get("summary") or fields.get("description")):
        return None
    text = " ".join(str(fields[k]) for k in ("summary", "description") if fields.get(k))
    return [("signal", {"text_signal": text, "observed_at": fields.get("created"), "name": obj.get("key")}, obj)]


_WHOLE_FILE = (
    ("Cloud Monitoring alert", _cloud_monitoring),
    ("Alertmanager webhook", _alertmanager),
    ("Prometheus range query", _prometheus_range),
    ("Cloud Monitoring time series", _cloud_time_series),
    ("Airflow REST export", _airflow_runs),
    ("dbt run results", _dbt_results),
    ("dbt manifest", _dbt_manifest),
    ("Kubernetes events", _cluster_events),
    ("status page", _status_page),
    ("Terraform plan", _infra_plan),
    ("issue tracker ticket", _ticket),
    ("build server", exports.build_server),
    ("service desk incident", exports.service_desk),
)
_PER_RECORD = (
    ("Cloud Logging export", _is_log_entry, _log_entry),
    ("BigQuery job list", _is_query_job, _query_job),
    ("OpenLineage events", _is_openlineage, _openlineage),
    ("Kubernetes events", _is_cluster_event, _cluster_event),
    ("GitHub commits", _is_hosted_commit, _hosted_commit),
    ("CloudTrail events", _is_cloud_api_call, _cloud_api_call),
    ("schema registry versions", _is_schema_version, _schema_version),
    ("Datadog events", _is_monitor_event, _monitor_event),
    ("log search result", exports.is_search_result, exports.search_result),
    ("inventory with expiry dates", exports.is_expiring, exports.expiring),
    ("warehouse query history", exports.is_warehouse_query, exports.warehouse_query),
)


# --- lineage read from code (parsed, never run) ------------------------------------------------------------------


def workflow_edges(source: str) -> list[tuple[str, str]]:
    """Task order in a Python workflow file: ``a >> [b, c]``, ``b << a``, ``a.set_downstream(b)``. Parsed only."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return []
    task_ids: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and isinstance(node.targets[0], ast.Name):
            named = next((k.value for k in node.value.keywords if k.arg == "task_id"), None)
            if isinstance(named, ast.Constant):
                task_ids[node.targets[0].id] = str(named.value)
    edges: list[tuple[str, str]] = []

    def names(node: ast.AST) -> list[str]:
        if isinstance(node, ast.Name):
            return [task_ids.get(node.id, node.id)]
        if isinstance(node, ast.List | ast.Tuple):
            return [n for e in node.elts for n in names(e)]
        if isinstance(node, ast.Call):
            return names(node.func)
        return []

    def chain(node: ast.AST) -> list[str]:
        """Record the edges inside a chain and return its right-hand end, which the next arrow continues from."""
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.RShift | ast.LShift):
            left, right = chain(node.left), chain(node.right)
            pairs = [(a, b) for a in left for b in right]
            edges.extend(pairs if isinstance(node.op, ast.RShift) else [(b, a) for a, b in pairs])
            return right
        return names(node)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Expr):
            continue
        if isinstance(node.value, ast.BinOp):
            chain(node.value)
        elif isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute) and node.value.args:
            method, owner, arg = node.value.func.attr, names(node.value.func.value), names(node.value.args[0])
            if method == "set_downstream":
                edges.extend((a, b) for a in owner for b in arg)
            elif method == "set_upstream":
                edges.extend((b, a) for a in owner for b in arg)
    return list(dict.fromkeys(edges))


_TARGET = re.compile(
    r"(?i)\b(?:create\s+(?:or\s+replace\s+)?(?:temp(?:orary)?\s+)?(?:materialized\s+)?(?:table|view)(?:\s+if\s+not\s+exists)?|"
    r"insert\s+(?:into|overwrite)(?:\s+table)?|merge(?:\s+into)?)\s+([`\"\w.\-]+)"
)
_SOURCE = re.compile(r"(?i)\b(?:from|join|using)\s+([`\"\w.\-]+)")
_REF = re.compile(r"\{\{\s*(?:ref|source)\(([^)]*)\)\s*\}\}")
_CTE = re.compile(r"(?i)(?:\bwith|,)\s+(\w+)\s+as\s*\(")
_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)


def sql_edges(stem: str, sql: str) -> list[tuple[str, str]]:
    """Table lineage of one SQL file. The file itself counts as the step that builds its target."""
    text = _COMMENT.sub(" ", sql)
    text = _REF.sub(lambda m: m.group(1).split(",")[-1].strip().strip("'\""), text)
    clean = lambda name: name.replace("`", "").replace('"', "").strip(".")  # noqa: E731
    targets = [clean(t) for t in _TARGET.findall(text)]
    skip = {c.lower() for c in _CTE.findall(text)} | {t.lower() for t in targets}
    sources = [clean(s) for s in _SOURCE.findall(text)]
    sources = [s for s in dict.fromkeys(sources) if s and s.lower() not in skip and not s.isdigit()]
    if not sources and not targets:
        return []
    return [(s, stem) for s in sources] + [(stem, t) for t in dict.fromkeys(targets)]
