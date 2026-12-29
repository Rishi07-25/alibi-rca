"""Tolerant bundle loader. Files are recognised by name hints and by content; nothing here crashes on bad input.

Every file is read through the gateway, so the loader only ever sees masked text.
"""

from __future__ import annotations

import json
import re
import shlex
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from typing import Any

from alibi.bundle import exports, formats, prose, tables
from alibi.bundle.parse import (
    ParseError,
    Record,
    as_float,
    as_list,
    get,
    get_ending,
    plain_key,
    raw_structure,
    skipped_lines,
    structured,
    time_key,
)
from alibi.bundle.records import (
    Alert,
    Bundle,
    CalendarEntry,
    CatalogEntry,
    Change,
    ExternalEvent,
    FileNote,
    LogLine,
    Maintenance,
    MetricPoint,
    PastIncident,
    RunRecord,
    Signal,
)
from alibi.clock import find_time, house_zone, month_first, stated_zone, zone_named
from alibi.evidence import EvidenceItem
from alibi.gateway import AccessDenied, ReadOnlyGateway
from alibi.investigate.lineage import norm
from alibi.timeutil import LEADING_TS, parse_ts

TS_KEYS = ("ts", "timestamp", "time", "datetime", "observed_at", "fired_at", "at", "date", "event_time", "created_at")
TS_KEYS += ("synced_at", "triggered_at", "not_after")
SIGNAL_TS_KEYS = (
    "executed_at",
    "occurred_at",
    "date_happened",
    "detected_at",
    "opened_at",
    "started_at",
    "created",
    "eventtime",
    "updated_at",
)
CATALOG_KEYS = ("tier", "criticality", "customer_facing", "business_impact", "sla", "slo", "consumers")
COMPONENT_KEYS = ("component", "service", "job", "job_name", "table", "source", "pipeline", "task", "resource", "target")
COMPONENT_KEYS += ("task_id", "dag_id", "workflow", "table_id", "model", "dataset", "test", "cmdb_ci")
COMPONENT_KEYS += (
    "entity",
    "app",
    "application",
    "task_name",
    "flow_name",
    "workflow_name",
    "deployment",
    "container",
    "function",
)
CHANGE_ID_KEYS = ("id", "change_id", "sha", "commit", "hash", "number", "key")
VERSION_KEYS = ("revision", "version", "image_tag", "tag", "release")
RUN_NAME_KEYS = ("run_name", "pipeline_name", "flow", "process")
READ_ONLY_ACTIONS = ("read", "get", "list", "describe", "login", "lookup")
SEGMENT_KEYS = ("segment", "hub", "region", "partition", "dimension", "label", "site", "tenant")
# Keys of a maintenance window that name what it covers, and keys that say nothing about that. Any other key may
# limit the window in a way that isn't understood, so such a window dismisses nothing.
SCOPE_KEYS = ("components", "component", "services", "service", "targets", "target", "systems", "system", "resources")
SCOPE_KEYS += ("resource", "assets", "asset", "tables", "table", "jobs", "job", "pipelines", "pipeline", "databases")
SCOPE_KEYS += ("database", "datasets", "dataset", "scope")
WINDOW_KEYS = ("start", "windowstart", "fromtime", "startsat", "end", "windowend", "totime", "endsat", "reason")
WINDOW_KEYS += ("description", "title", "summary", "name", "id", "windowid", "ticket", "changeid", "type", "kind")
WINDOW_KEYS += ("status", "state", "owner", "team", "author", "createdby", "createdat", "updatedat", "approvedby")
WINDOW_KEYS += ("requestedby", "approver", "note", "notes", "comment", "timezone", "tz")
PLATFORM_WIDE = ("all", "*", "platform", "global", "everything", "entire platform", "whole platform", "all systems")
UNREAD_SCOPE = "(?)"  # names no component, so a window that holds only this covers nothing
_UNPRINTABLE = re.compile(r"[\s\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]+")

_LEVEL = re.compile(r"\b(TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERROR|ERR|CRITICAL|FATAL|SEVERE)\b")
_BRACKET_COMPONENT = re.compile(r"\[([A-Za-z][\w.\-/]{1,80})\]")
_KV_COMPONENT = re.compile(r"\b(?:component|service|job|logger|source)=([\w.\-/]+)")
_COLON_COMPONENT = re.compile(r"^\s*([A-Za-z][\w.\-]{1,60}):\s")
_THREAD_THEN_LOGGER = re.compile(r"^\[[^\]]+\]\s+[\w.$]+\s+-\s")  # Java: ERROR [thread-1] c.a.Planner - message
_EXCEPTION_NAME = re.compile(r"(?:Error|Exception|Warning)$")
_NAME_FIRST = re.compile(r"^\s*([A-Za-z][A-Za-z0-9]*(?:[_\-][A-Za-z0-9]+)+)\s")  # "orders_load batch 12 written"
_FROM_TO = re.compile(r"(?i)\bfrom\s+([\d.]+\s?\w{0,4}?|true|false)\s+to\s+([\d.]+\s?\w{0,4}?|true|false)\b")
_OLD_TO_NEW = re.compile(r"^(?:[^\n:=]{1,120}[:=]\s*)?(\S[^\n]{0,80}?)\s*(?:->|=>|→)\s*(\S[^\n]{0,80})$")
_GITLOG = re.compile(r"^commit ([0-9a-f]{7,40})\b[^\n]*$", re.M)
_SNAKE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_GIT_STAT = re.compile(r"^\s(\S[^|\n]*?)\s+\|\s+(?:\d+|Bin)\b")
_LOG_SOURCE = re.compile(r"^\{[^}]{1,80}\}\s*")  # Airflow writes {file.py:123} between the time and the level
_LOG_OWNER = (re.compile(r"\btask_id=([\w.\-]+)"), re.compile(r"\bdag_id=([\w.\-]+)"))
_RUN_OK = re.compile(
    r"(?i)\bmarking task as success|\b(?:job|task|run|pipeline)\b.{0,60}\b(?:succeeded|completed successfully)\b"
)
_RUN_BAD = re.compile(
    r"(?i)\bmarking task as failed|\bexited with (?:return |exit )?code -?(?!0\b)\d+|\bgiving up\b|"
    r"\b(?:job|task|run|pipeline)\b.{0,60}\b(?:failed|aborted|was killed)\b"
)
_FAILURE_WORDS = re.compile(r"(?i)\b(?:fail(?:ed|s|ing|ure)?|crash(?:ed|es|ing)?|aborted)\b")
_NOT_A_TICKET = ("readme", "runbook", "postmortem", "post_mortem", "design", "notes", "license")
_PLAIN_FILE_NAMES = (
    "main",
    "app",
    "index",
    "__init__",
    "setup",
    "values",
    "config",
    "settings",
    "utils",
    "handler",
    "run",
    "job",
)
_PLAIN_FILE_NAMES += ("schema", "export", "deployment", "encoder", "writer", "reader", "fetch", "client", "service", "model")
_PLAIN_FILE_NAMES += ("requirements", "package", "pyproject", "pom", "build", "dockerfile", "chart", "main_test")
SAME_RUN_SECONDS = 120
MAX_CONTEXT = 1500  # characters of a stack trace kept with its error line
_INNER_ERROR = re.compile(
    r"(?<![\w=\"'])(?:ERROR|FATAL)(?![\w=])|\b[A-Z]\w+ Error in\b"
)  # another tool's line inside an INFO line

CHANGE_KIND_WORDS = {
    "permission": ("permission", "iam", "role", "acl", "access", "credential", "grant", "revoke", "service account", "key rotat"),
    "schema": ("schema", "contract", "ddl", "migration", "column"),
    "config": ("config", "setting", "flag", "parameter", "threshold", "window"),
    "deploy": ("deploy", "release", "rollout", "version"),
    "infra": ("infra", "terraform", "scaling", "instance", "node pool", "network", "quota", "machine", "memory", "cpu"),
    "data": ("data", "source", "partition", "backfill", "feed"),
    "dependency": ("dependency", "library", "upgrade", "package", "sdk", "api"),
    "commit": ("commit", "code", "merge", "pr", "pull request", "refactor", "fix"),
}

NAME_HINTS: list[tuple[str, tuple[str, ...]]] = [
    ("signal", ("signal", "trigger")),
    ("maintenance", ("maintenance", "calendar", "freeze", "planned")),
    ("lineage", ("lineage", "dag", "depend", "graph", "topology")),
    ("changes", ("change", "commit", "deploy", "audit", "release", "gitlog", "git_log")),
    ("runs", ("run", "job_history", "execution", "history")),
    ("metrics", ("metric", "kpi", "timeseries", "series")),
    ("alerts", ("alert", "alarm", "page")),
    ("events", ("event", "status", "vendor", "provider", "external")),
    ("incidents", ("incident", "postmortem", "post_mortem", "rca")),
    ("catalog", ("catalog", "ownership", "criticality", "business", "slo")),
    ("schema", ("schema", "contract", "ddl")),
    ("config", ("config", "conf", "settings", "env", "params")),
    ("logs", ("log",)),
]


def load_bundle(gateway: ReadOnlyGateway, name: str) -> Bundle:
    bundle = Bundle(name=name)
    signal_candidates: list[tuple[int, str, Any]] = []
    diffs: list[tuple[str, str]] = []
    built: dict[str, list[str]] = {}  # the tables that each SQL file builds
    code_lineage: list[tuple[str, str, str]] = []  # read from SQL and workflow files, used only when none is given
    texts: dict[str, str] = {}
    for relpath in gateway.list_files():
        try:
            texts[relpath] = gateway.read_text(relpath)
        except (AccessDenied, FileNotFoundError, OSError) as exc:
            bundle.problems.append(f"{relpath}: could not read ({exc})")
    house, by_system = house_zone(list(texts.values()))
    for relpath, text in texts.items():
        zone = stated_zone(text)
        if zone is None and house is not None and (by_system or _LOCAL_TIMES.search(text[:400]) or prose.report_strength(text)):
            zone = house
            bundle.local_time_sources[relpath] = str(house)
        bundle.time_styles[relpath] = (zone, month_first(text))
        try:
            kind, reason = _ingest(bundle, gateway, relpath, text, signal_candidates, diffs)
            code_lineage += _code_lineage(gateway, relpath, text)
            if relpath.lower().endswith(".sql"):
                stem = PurePosixPath(relpath).stem
                built[relpath] = [t for s, t in formats.sql_edges(stem, text) if s == stem]
        except (ParseError, ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError, RecursionError) as exc:
            kind, reason = "malformed", f"{type(exc).__name__}: {exc}"
            bundle.problems.append(f"{relpath}: malformed, skipped ({exc})")
        bundle.files.append(FileNote(relpath, kind, reason))
    for relpath in gateway.truncated:
        bundle.problems.append(f"{relpath}: over the size limit; only its first and last lines were read, not the middle")
    for refused in gateway.refused:
        bundle.problems.append(f"refused: {refused}")
    _attach_diffs(bundle, gateway, diffs)
    if not bundle.lineage and code_lineage:
        bundle.lineage = code_lineage
        bundle.problems.append("no lineage file; lineage was read from the SQL and workflow code")
    if not bundle.runs:
        _runs_from_logs(bundle)
    if not bundle.metrics or not bundle.lineage:
        bundle.metrics += bundle.run_numbers
    _name_after_tables(bundle, built)
    _choose_signal(bundle, gateway, signal_candidates)
    bundle.logs.sort(key=lambda r: r.ts or _EPOCH0)
    bundle.metrics.sort(key=lambda r: r.ts)
    bundle.changes.sort(key=lambda c: (c.ts or _EPOCH0, c.id))
    return bundle


_LOCAL_TIMES = re.compile(r"(?i)(?:_|\b)local(?:_|\b)|\blokal|ortszeit")
_EPOCH0 = datetime(1970, 1, 1, tzinfo=UTC)


def _hint(relpath: str) -> str | None:
    lower = relpath.lower()
    stem = PurePosixPath(lower).name
    for kind, words in NAME_HINTS:
        if any(_names(w, stem) for w in words):
            return kind
    parent = "/".join(PurePosixPath(lower).parts[:-1])
    for kind, words in NAME_HINTS:
        if any(_names(w, parent) for w in words):
            return kind
    return None


def _names(word: str, text: str) -> bool:
    """A short word has to stand at the start of a part of the name, so "slo" is not found inside a longer word."""
    return re.search(rf"(?<![a-z]){word}s?(?![a-z])", text) is not None if len(word) <= 3 else word in text


def _ingest(
    bundle: Bundle,
    gw: ReadOnlyGateway,
    relpath: str,
    text: str,
    signal_candidates: list[tuple[int, str, Any]],
    diffs: list[tuple[str, str]],
) -> tuple[str, str]:
    lower = relpath.lower()
    parts = PurePosixPath(lower).parts
    if parts and parts[0] == "replay":
        bundle.replay_files.append(relpath)
        return "replay", "under replay/"
    if not text.strip():
        return "empty", "empty file"
    if _GITLOG.search(text) and all(
        not line.strip() or line.lstrip().startswith("#") for line in text[: _GITLOG.search(text).start()].splitlines()
    ):
        n = _parse_gitlog(bundle, relpath, text)
        return "changes", f"git log text ({n} commits)"
    sections = _change_sections(text)
    if sections:
        for rec, first, last in sections:
            _change(bundle, relpath, gw.store.line_id(relpath, first, last), rec)
        return "changes", f"change sections ({len(sections)} entries)"
    if lower.endswith((".diff", ".patch")) or text.startswith("diff --git") or ("\n+++ " in text and "\n--- " in text):
        diffs.append((relpath, text))
        return "diff", "unified diff content"
    hint = _hint(relpath)
    if lower.endswith(".sql"):
        (bundle.schema_files if hint == "schema" else bundle.sql_files).append(relpath)
        return ("schema" if hint == "schema" else "sql"), "SQL file"
    parsed = structured(relpath, text)
    if parsed is not None:
        records, fmt = parsed
        if fmt == "jsonl":
            _note_skipped(bundle, relpath, skipped_lines(text, len(records)))
        known = formats.recognise(_whole(relpath, text), records)
        if known is not None:
            name, items = known
            return _dispatch_known(bundle, gw, relpath, items, signal_candidates), f"{fmt}; {name}"
        records = exports.joined_times(tables.zoned(records))
        kind = _structured_kind(hint, records, relpath, text)
        shape = _by_columns(bundle, gw, relpath, kind, hint, records)
        if shape is not None:
            return shape, f"{fmt}; column contents"
        _dispatch(bundle, gw, relpath, text, kind, records, signal_candidates)
        return kind, f"{fmt}; {'name hint' if kind == hint else 'content'}"
    planned = exports.planned_changes(relpath, text)
    if planned:
        for rec, first, last in planned:
            _change(bundle, relpath, gw.store.line_id(relpath, first, last), rec)
        return "changes", f"change calendar ({len(planned)} entries)"
    mails = exports.notices(text)
    if mails:
        for rec, first, last in mails:
            _change(bundle, relpath, gw.store.line_id(relpath, first, last), rec)
        return "changes", f"mailbox ({len(mails)} notices)"
    entries = prose.calendar_entries(text) if "BEGIN:VCALENDAR" in text[:200] else []
    if entries:
        zone = bundle.time_styles[relpath][0] or UTC
        for first, last, title, start, end in entries:
            begin, over = (t.replace(tzinfo=zone).astimezone(UTC) for t in (start, end))
            bundle.calendar.append(CalendarEntry(gw.store.line_id(relpath, first, last), title, begin, over))
        return "calendar", f"calendar file ({len(entries)} entries)"
    releases = exports.helm_releases(text)
    if releases:
        for rec, first, last, diff in releases:
            _change(bundle, relpath, gw.store.line_id(relpath, first, last), rec)
            bundle.changes[-1].diff = diff
        return "changes", f"Helm history ({len(releases)} releases)"
    applied = formats.infra_output(text)
    if applied:
        when = prose.reported_at(text)
        for rec, first, last in applied:
            _change(bundle, relpath, gw.store.line_id(relpath, first, last), rec | {"applied_at": when})
        return "changes", f"Terraform output ({len(applied)} resources)"
    logfmt = _logfmt(text)
    if logfmt:
        for rec, line in logfmt:
            _log_record(bundle, relpath, gw.store.line_id(relpath, line, line), rec)
        return "logs", f"key-value log ({len(logfmt)} lines)"
    if _is_log(text):
        n = _parse_text_log(bundle, relpath, text)
        return "logs", f"text log ({n} timestamped lines)"
    if hint == "signal" or (
        hint in ("alerts", "incidents")
        and lower.endswith((".txt", ".md", ".eml", "alert", "incident"))
        and not any(w in lower for w in _NOT_A_TICKET)
    ):
        signal_candidates.append((0 if hint == "signal" else 1, relpath, text))
        return "signal", "name hint, plain text"
    drawn = [(rec, line) for rec, line in tables.zoned(tables.text_tables(text))]  # type: ignore[arg-type]
    if drawn and (shape := _by_columns(bundle, gw, relpath, "unknown", None, drawn)) is not None:
        return shape, "table in plain text"
    if hint == "lineage" and "->" in text:
        _parse_arrow_lineage(bundle, relpath, text)
        return "lineage", "arrow edges"
    if hint in ("config", "schema"):
        (bundle.config_files if hint == "config" else bundle.schema_files).append(relpath)
        return hint, "name hint"
    if lower.endswith((".ini", ".conf", ".toml", ".properties", ".cfg")):
        bundle.config_files.append(relpath)
        return "config", "config file extension"
    return "unknown", "not recognised; available to search"


_READABLE = ("runs", "changes", "metrics")


def _by_columns(
    bundle: Bundle, gw: ReadOnlyGateway, relpath: str, kind: str, hint: str | None, records: list[tuple[Record, int | None]]
) -> str | None:
    """Load a table by what its columns hold, when its names did not say it all. None leaves it to the usual readers."""
    if records and any(isinstance(v, list) for v in records[0][0].values()):  # the time may sit in a list of targets
        records = [(rec | {"first_time": t} if (t := _time_inside(rec)) else rec, line) for rec, line in records]
    rows = [rec for rec, _ in records]
    if kind not in (*_READABLE, "unknown", "catalog", "schema", "maintenance", "events") or len(rows) < 2:
        return None
    shape = tables.profile(rows, bundle.time_styles.get(relpath, (None, False))[1])
    found = shape.kind()
    if kind == "maintenance" and _marked_days_table(bundle, gw, relpath, records, shape):
        return "calendar"
    figures_only = found == "metrics" and not (shape.ids or shape.people or shape.versions)
    if kind in _READABLE and _reads_well(kind, rows) and not (kind == hint == "changes" and figures_only):
        return None
    if found is None or (kind in ("catalog", "maintenance", "schema") and not (found == "changes" or found == "metrics")):
        return None
    if kind == "events" and not figures_only:
        return None
    if kind in ("runs", "changes") and found != kind and not (kind == "changes" and figures_only):
        return None
    if found == "metrics":
        _wide_table(bundle, gw, relpath, records, shape)
        return "metrics"
    columns = tables.named_columns(found, shape)
    if get(rows[0], *COMPONENT_KEYS) is not None:
        columns.pop("component", None)
    for i, (rec, line) in enumerate(records):
        eid = _rid(gw, relpath, rec, line, i)
        full = tables.fill(tables.with_start(rec, shape.times) if found == "changes" else rec, columns)
        if found == "changes" and not shape.sentences:  # a list of releases: every cell together says what changed
            full |= {"summary": _all_text(rec)}
        _HANDLERS[found](bundle, relpath, eid, full)
    if found == "runs":
        for column in shape.numbers:
            for i, (rec, line) in enumerate(records):
                value, (ts, _) = as_float(rec.get(column)), _ts(bundle, relpath, rec.get(columns["ts"]))
                if value is not None and ts is not None:
                    job = _str(rec.get(columns.get("job", ""))) or _stem(relpath)
                    bundle.run_numbers.append(MetricPoint(_rid(gw, relpath, rec, line, i), ts, column, value, job))
    return found


def _marked_days_table(
    bundle: Bundle, gw: ReadOnlyGateway, relpath: str, records: list[tuple[Record, int | None]], shape: tables.Profile
) -> bool:
    """A calendar with one date per row, such as public holidays or closing days. Days with the same mark share a title."""
    if len(shape.times) != 1 or shape.numbers or not (shape.labels or shape.sentences):
        return False
    marks = [c for c in shape.labels if shape.distinct[c] * 3 <= shape.rows] or shape.labels[:1] or shape.sentences[:1]
    for i, (rec, line) in enumerate(records):
        start, _ = _ts(bundle, relpath, rec.get(shape.times[0]))
        if start is not None:
            title = ", ".join(f"{c} {rec.get(c)}" for c in marks)
            bundle.calendar.append(CalendarEntry(_rid(gw, relpath, rec, line, i), title, start, start + timedelta(days=1)))
    return True


def _reads_well(kind: str, rows: list[Record]) -> bool:
    """Do the usual field names already give what this kind of record needs?"""
    probe = Bundle(name="probe")
    sample = rows[:: max(1, len(rows) // 5)][:5]
    if kind == "metrics":
        labelled = {str(k).lower() for k in (*SEGMENT_KEYS, *COMPONENT_KEYS)}
        if any(get(r, "value", "val", "y") is not None and get(r, "metric", "metric_name", "name", "series") for r in sample):
            return True
        shape = tables.profile(rows)
        split = tables.label_columns(rows, shape) if shape.times else []
        return bool(shape.times) and shape.times[0].lower() in TS_KEYS and all(c.lower() in labelled for c in split)
    for rec in sample:
        _HANDLERS[kind](probe, "probe", "probe", rec)
    if kind == "runs":
        return any(r.started_at and r.status != "unknown" and r.job != "probe" for r in probe.runs)
    return bool(probe.changes) and any(c.ts and c.summary for c in probe.changes)


def _wide_table(
    bundle: Bundle, gw: ReadOnlyGateway, relpath: str, records: list[tuple[Record, int | None]], shape: tables.Profile
) -> None:
    """A column of times and several columns of numbers, perhaps split by a label. Each column and label is a series.

    With a split, the total over all labels is a series as well, because a label that vanishes leaves no row behind.
    """
    split = tables.label_columns([rec for rec, _ in records], shape)
    component = re.sub(r"[\W_]*\d{4,}[\d\W_]*$", "", _stem(relpath)) or _stem(relpath)
    totals: dict[tuple[str, datetime], tuple[float, list[int]]] = {}
    for i, (rec, line) in enumerate(records):
        ts, _ = _ts(bundle, relpath, rec.get(shape.times[0]))
        if ts is None:
            continue
        eid = _rid(gw, relpath, rec, line, i)
        segment = " / ".join(str(rec.get(c)) for c in split) or None
        for column in shape.numbers:
            value = tables.number(rec.get(column))
            if value is None:
                continue
            bundle.metrics.append(MetricPoint(eid, ts, column, value, component, segment))
            if split and not _NOT_ADDED.search(column):
                before, where = totals.get((column, ts), (0.0, []))
                totals[(column, ts)] = (before + value, [*where, line or 0])
    for (column, ts), (value, where) in totals.items():
        eid = gw.store.line_id(relpath, min(where), max(where)) if min(where) else f"{relpath}#r0"
        bundle.metrics.append(MetricPoint(eid, ts, column, value, component, None))


def _whole(relpath: str, text: str) -> Any:
    if relpath.lower().endswith((".csv", ".tsv", ".jsonl", ".ndjson")):
        return None
    try:
        return raw_structure(relpath, text)
    except (json.JSONDecodeError, ValueError, ParseError):
        return None


def _code_lineage(gw: ReadOnlyGateway, relpath: str, text: str) -> list[tuple[str, str, str]]:
    lower = relpath.lower()
    if lower.startswith("replay/"):
        return []
    if lower.endswith(".sql"):
        edges = formats.sql_edges(PurePosixPath(relpath).stem, text)
    elif lower.endswith(".py"):
        edges = formats.workflow_edges(text)
    else:
        return []
    if not edges:
        return []
    eid = gw.store.line_id(relpath, 1, max(1, len(text.splitlines())))
    return [(u, d, eid) for u, d in edges]


def _dispatch_known(
    bundle: Bundle,
    gw: ReadOnlyGateway,
    relpath: str,
    items: list[tuple[str, Record, Any, int | None]],
    signal_candidates: list[tuple[int, str, Any]],
) -> str:
    """Load the records of a recognised export. One file can hold several kinds, such as logs and audit changes."""
    metric_rows = [rec for kind, rec, _, _ in items if kind == "metrics"]
    varying = _row_identifiers(metric_rows)
    kinds: dict[str, int] = {}
    ids: dict[int, str] = {}
    skipped = 0
    for kind, rec, original, line in items:
        kinds[kind] = kinds.get(kind, 0) + 1
        eid = ids.setdefault(id(original), "") or _rid(gw, relpath, original, line, len(ids) - 1)
        ids[id(original)] = eid
        if kind == "signal":
            signal_candidates.append((1, eid, rec))
        elif kind == "lineage":
            if rec.get("from") and rec.get("to"):
                bundle.lineage.append((_clean(rec["from"]), _clean(rec["to"]), eid))
        elif kind == "metrics":
            skipped += not _metric(bundle, relpath, eid, _metric_component(rec, varying, relpath), [])
        else:
            _HANDLERS[kind](bundle, relpath, eid, rec)
    _note_skipped(bundle, relpath, skipped)
    return max(kinds, key=lambda k: kinds[k]) if kinds else "unknown"


_ZONE_AFTER = re.compile(r" ([A-Z]{3,5})\b")
_MAYBE_TIME = re.compile(r"^\[?(?:\d{1,4}[/.\- ]|[A-Z][a-z]{2}[ ,])")


def _leading_time(line: str) -> tuple[str, int] | None:
    """The time that a log line starts with, and where the rest of the line begins."""
    m = LEADING_TS.match(line)
    if m:
        zone = _ZONE_AFTER.match(line, m.end())  # 11:45:10 EST INFO ...
        if zone and zone_named(zone.group(1)) is not None:
            return f"{m.group('ts')} {zone.group(1)}", zone.end()
        return m.group("ts"), m.end()
    if not _MAYBE_TIME.match(line):
        return None
    found = find_time(line[:48])
    if found is None or found[2] > 5 or ":" not in line[found[2] : found[3]]:
        return None
    return line[found[2] : found[3]], found[3]


def _is_log(text: str) -> bool:
    lines = [ln for ln in text.splitlines() if ln.strip()][:200]
    if not lines:
        return False
    stamped = sum(1 for ln in lines if _leading_time(ln.strip()) is not None)
    return stamped / len(lines) >= 0.3


_PAIR = re.compile(r"\s*[\w.\-]+=\S")
# Percentages, ratios and averages can't be added across groups without what they were divided by.
_NOT_ADDED = re.compile(r"(?i)%|(?<![a-z])(?:pct|percent(?:age)?|ratio|rate|share|avg|average|mean|median|p\d\d)(?![a-z])")


def _logfmt(text: str) -> list[tuple[Record, int]]:
    """Read key-value log lines only when they explicitly contain a time, level and message."""
    lines = [(i, line) for i, line in enumerate(text.splitlines(), 1) if line.strip()]
    if sum(bool(_PAIR.match(line)) for _, line in lines) * 2 < len(lines):
        return []
    found: list[tuple[Record, int]] = []
    for i, line in lines:
        try:
            fields = shlex.split(line)
        except ValueError:
            continue
        if any("=" not in field for field in fields):
            continue
        rec = dict(field.split("=", 1) for field in fields)
        if (
            get(rec, *TS_KEYS) is not None
            and parse_ts(get(rec, *TS_KEYS))[0] is not None
            and str(get(rec, "level", "severity", "lvl") or "").upper() in _LEVEL_NAMES
            and get(rec, "message", "msg", "text", "event") is not None
        ):
            found.append((rec, i))
    return found if lines and len(found) / len(lines) >= 0.5 else []


_LEVEL_NAMES = frozenset(("TRACE", "DEBUG", "INFO", "NOTICE", "WARN", "WARNING", "ERROR", "ERR", "CRITICAL", "FATAL", "SEVERE"))


def _structured_kind(hint: str | None, records: list[tuple[Record, int | None]], relpath: str, text: str) -> str:
    keys: set[str] = set()
    for rec, _ in records[:20]:
        keys |= {str(k).lower() for k in rec} | {_SNAKE.sub("_", str(k)).lower() for k in rec}
        keys |= {time_key(k)[0].lower() for k in rec}
    if hint == "signal":
        return "signal"
    by_content = _content_kind(keys, records, relpath, text)
    if by_content in (None, "signal") and hint:
        return hint
    return by_content or hint or "unknown"


def _content_kind(keys: set[str], records: list[tuple[Record, int | None]], relpath: str, text: str) -> str | None:
    def has(*names: str) -> bool:
        return any(n in keys for n in names)

    try:
        obj = raw_structure(relpath, text) if not relpath.lower().endswith((".csv", ".jsonl", ".tsv")) else None
    except (json.JSONDecodeError, ValueError):
        obj = None
    if isinstance(obj, dict) and ("edges" in obj or "nodes" in obj):
        return "lineage"
    if (
        isinstance(obj, dict)
        and len(records) == 1
        and has("metric", "value", "observed", "current", "condition", "threshold", "alertname", "alert", "status")
    ):
        return "signal"
    if has("from", "source", "upstream") and has("to", "target", "downstream") and not has("value", "status"):
        return "lineage"
    if has("root_cause", "postmortem", "resolution", "cause"):
        return "incidents"
    if has("sha", "commit", "change_id", "diff", "diff_file", "patch") or (
        has("kind", "type", "change_type", "category") and has("author", "summary", "description", "old_value", "new_value")
    ):
        return "changes"
    if has("deployed_at") or (has("revision", "image_tag") and not has("status", "state", "result")):
        return "changes"
    if (
        has("status", "state", "result", "phase", "exec_phase")
        and has("job", "job_name", "task", "pipeline", "dag")
        and has("started_at", "start", "start_time", "ts", "timestamp", "time")
    ):
        return "runs"
    if has("value", "val") and has(*TS_KEYS) and has("metric", "name", "metric_name", "series"):
        return "metrics"
    if (
        has("start", "window_start", "planned_start", "from_time")
        and has("end", "window_end", "planned_end", "to_time")
        and has("reason", "description")
    ):
        return "maintenance"
    if has(*CATALOG_KEYS) and has("component", "service", "name", "table", "job") and not has(*TS_KEYS):
        return "catalog"
    if has("service", "provider", "vendor") and has("status", "impact"):
        return "events"
    if has("alert", "alertname", "rule", "alert_name"):
        return "alerts"
    if has("message", "msg") and has("level", "severity") and has(*TS_KEYS):
        return "logs"
    if len(records) == 1 and has("metric", "value", "observed", "current", "condition", "threshold"):
        return "signal"
    if has(*TS_KEYS) and len(records) > 3 and _numeric_columns(records):
        return "metrics"
    return None


def _numeric_columns(records: list[tuple[Record, int | None]]) -> list[str]:
    sample = records[0][0]
    cols = []
    for k in sample:
        if str(k).lower() in TS_KEYS or str(k).lower() in SEGMENT_KEYS or str(k).lower() in COMPONENT_KEYS:
            continue
        if all(as_float(r.get(k)) is not None for r, _ in records[:10]):
            cols.append(k)
    return cols


def _rid(gw: ReadOnlyGateway, relpath: str, rec: Record, line: int | None, index: int) -> str:
    if line is not None:
        return gw.store.line_id(relpath, line)
    eid = f"{relpath}#r{index}"
    gw.store.add(EvidenceItem(eid, relpath, "record", json.dumps(rec, default=str, sort_keys=True)))
    return eid


def _ts(bundle: Bundle, relpath: str, value: Any) -> tuple[datetime | None, str | None]:
    zone, us_dates = bundle.time_styles.get(relpath.split("#", 1)[0], (None, False))
    dt, assumed = parse_ts(value, zone or UTC, us_dates)
    if assumed and zone is not None and relpath in bundle.local_time_sources:
        bundle.used_local_time.add(relpath)
    if assumed and zone is None and relpath not in bundle.assumed_utc_sources:
        bundle.assumed_utc_sources.append(relpath)
    return dt, (str(value) if value is not None else None)


def _dispatch(
    bundle: Bundle,
    gw: ReadOnlyGateway,
    relpath: str,
    text: str,
    kind: str,
    records: list[tuple[Record, int | None]],
    signal_candidates: list[tuple[int, str, Any]],
) -> None:
    if kind == "signal":
        priority = 0 if "signal" in relpath.lower() else 1
        for i, (rec, line) in enumerate(records):
            signal_candidates.append((priority, _rid(gw, relpath, rec, line, i), rec))
        return
    if kind == "lineage":
        _parse_lineage(bundle, gw, relpath, text, records)
        return
    if kind in ("config", "schema"):
        (bundle.config_files if kind == "config" else bundle.schema_files).append(relpath)
        return
    if kind != "metrics" and kind not in _HANDLERS:
        return
    numeric = _numeric_columns(records) if kind == "metrics" and records else []
    varying = _row_identifiers([rec for rec, _ in records]) if kind == "metrics" else set()
    if kind == "changes" and len(records) > 1 and get(records[0][0], *CHANGE_ID_KEYS) is None:
        own = tables.profile([rec for rec, _ in records]).ids[:1]  # the tool's own number, whatever its column is called
        columns = {"id": own[0]} if own else {}
        records = [(tables.fill(rec, columns), line) for rec, line in records]
    skipped = 0
    for i, (rec, line) in enumerate(records):
        eid = _rid(gw, relpath, rec, line, i)
        if kind == "metrics":
            skipped += not _metric(bundle, relpath, eid, _metric_component(rec, varying, relpath), numeric)
        else:
            _HANDLERS[kind](bundle, relpath, eid, rec)
    _note_skipped(bundle, relpath, skipped)


def _row_identifiers(rows: list[Record]) -> set[str]:
    if len(rows) < 4:
        return set()
    return {
        str(key)
        for key in rows[0]
        if plain_key(key) in {plain_key(name) for name in COMPONENT_KEYS}
        and all(row.get(key) not in (None, "") for row in rows)
        and len({str(row[key]) for row in rows}) == len(rows)
    }


def _metric_component(rec: Record, varying: set[str], relpath: str) -> Record:
    if not varying:
        return rec
    cleaned = {key: value for key, value in rec.items() if str(key) not in varying}
    if get(cleaned, *COMPONENT_KEYS) is None:
        cleaned["component"] = _stem(relpath)
    return cleaned


def _note_skipped(bundle: Bundle, relpath: str, rows: int) -> None:
    """One entry per file that says how many of its rows could not be used."""
    if rows <= 0:
        return
    head, tail = f"{relpath}: ", " rows unreadable, skipped"
    for i, p in enumerate(bundle.problems):
        if p.startswith(head) and p.endswith(tail):
            bundle.problems[i] = f"{head}{rows + int(p[len(head) : -len(tail)])}{tail}"
            return
    bundle.problems.append(f"{head}{rows}{tail}")


def _alert(bundle: Bundle, relpath: str, eid: str, rec: Record) -> None:
    rec = _with_nested(rec)
    fired, raw = _ts(bundle, relpath, get(rec, "fired_at", "triggered_at", "starts_at", "startsat", *TS_KEYS))
    bundle.alerts.append(
        Alert(
            evidence_id=eid,
            name=_clean(
                get(rec, "alertname", "alert_name", "rule", "title", "monitor_name", "name", "alert_type")
                or (rec.get("alert") if isinstance(rec.get("alert"), str) else "alert")
            ),
            component=_name(get(rec, *COMPONENT_KEYS)),
            fired_at=fired,
            fired_at_raw=raw,
            severity=_str(get(rec, "severity", "priority", "level")),
            message=str(
                get(rec, "message", "description", "summary", "text")
                or (rec.get("details") if isinstance(rec.get("details"), str) else "")
            ),
            over=str(get(rec, "status", "state") or "").lower() in ("closed", "resolved", "ok", "cleared", "inactive"),
        )
    )


def _log_record(bundle: Bundle, relpath: str, eid: str, rec: Record) -> None:
    ts, raw = _ts(bundle, relpath, get(rec, *TS_KEYS))
    bundle.logs.append(
        LogLine(
            evidence_id=eid,
            ts=ts,
            ts_raw=raw,
            level=_level(str(get(rec, "level", "severity", "lvl") or "INFO")),
            component=_name(get(rec, *COMPONENT_KEYS, "logger")) or _stem(relpath),
            message=str(get(rec, "message", "msg", "text", "event") or ""),
            context=" ".join(f"{k}={v}" for k, v in rec.items() if isinstance(v, str | int) and str(k).lower() not in TS_KEYS)[
                :MAX_CONTEXT
            ],
        )
    )


def _metric(bundle: Bundle, relpath: str, eid: str, rec: Record, numeric: list[str]) -> bool:
    """Add the points of one row. False when its time or every value is unreadable."""
    ts, _ = _ts(bundle, relpath, get(rec, *TS_KEYS, "hour", "window"))
    if ts is None:
        return False
    component = _name(get(rec, *COMPONENT_KEYS))
    segment = _name(get(rec, *SEGMENT_KEYS))
    value = as_float(get(rec, "value", "val", "y"))
    name = _name(get(rec, "metric", "metric_name", "name", "series"))
    if value is not None and name:
        bundle.metrics.append(MetricPoint(eid, ts, name, value, component, segment))
        return True
    added = False
    for col in numeric:
        v = as_float(rec.get(col))
        if v is not None:
            bundle.metrics.append(MetricPoint(eid, ts, _clean(col), v, component, segment))
            added = True
    return added


def _run(bundle: Bundle, relpath: str, eid: str, rec: Record) -> None:
    started, _ = _ts(bundle, relpath, get(rec, "started_at", "start", "start_time", *TS_KEYS) or get_ending(rec, "time", "at"))
    ended, _ = _ts(bundle, relpath, get(rec, "ended_at", "end", "end_time", "finished_at"))
    bundle.runs.append(
        RunRecord(
            evidence_id=eid,
            job=_clean(
                get(rec, "job", "job_name", "task", "pipeline", "dag", "name", *COMPONENT_KEYS, *RUN_NAME_KEYS) or _stem(relpath)
            ),
            started_at=started,
            ended_at=ended,
            status=str(
                _outcome(get(rec, "status", "state", "result", "exec_phase", "phase"))
                or _status_word(rec)
                or get_ending(rec, "status", "statename", "conclusion", "outcome", "state", "phase", "result")
                or _from_exit_code(get(rec, "exit_code", "return_code", "exitcode", "rc"))
                or "unknown"
            ).lower(),
            error=str(get(rec, "error", "message", "reason") or get_ending(rec, "errormessage", "message", "exception") or ""),
            rows=as_float(get(rec, "rows", "records", "row_count", "rows_written", "rows_produced", "rows_affected")),
            segment=_name(get(rec, *SEGMENT_KEYS)),
        )
    )


def _outcome(value: Any) -> Any:
    """Some tools nest the state: {life cycle: TERMINATED, result: SUCCESS}. The result says how the run ended."""
    if not isinstance(value, dict):
        return value
    return get_ending(value, "result", "resultstate", "outcome", "conclusion") or get_ending(value, "status", "state", "phase")


def _status_word(rec: Record) -> str | None:
    """The status in words, when a tool writes both a code and what the code means."""
    for k, v in rec.items():
        if re.search(r"(?i)status|outcome|result", str(k)) and isinstance(v, str) and v.strip().lower() in tables.OUTCOMES:
            return v
    return None


def _from_exit_code(value: Any) -> str | None:
    code = as_float(value)
    return None if code is None else "success" if code == 0 else f"failed (exit code {value})"


def _time_inside(rec: Record) -> Any:
    """The earliest time in the lists of a record, such as the first target that a rollout reached."""
    found = []
    for v in rec.values():
        for item in v if isinstance(v, list) else []:
            if isinstance(item, dict) and (t := get_ending(item, "timestamp", "date", "time", "at")):
                found.append(t)
    return min(found, key=str, default=None)


def _change(bundle: Bundle, relpath: str, eid: str, rec: Record) -> None:
    rec = _with_nested(rec)
    if str(get(rec, "operation", "action", "method") or "").lower() in READ_ONLY_ACTIONS:
        return  # audit logs also record who looked at something
    ts, raw = _ts(
        bundle,
        relpath,
        get(rec, "deployed_at", "applied_at", "committed_at", "merged_at", "start_date", "implemented_at", *TS_KEYS)
        or get_ending(rec, "timestamp", "date", "time", "at")
        or _time_inside(rec),
    )
    inline = str(get(rec, "diff", "patch") or "").strip()
    inline = "" if "\n" in inline else inline
    summary = str(get(rec, "summary", "message", "description", "title", "subject") or get(rec, "change", "notes") or "")
    if inline and not get(rec, "summary", "message", "description"):
        summary = f"{summary}: {inline}".strip(": ")
    brief = str(get(rec, "short_description") or "")
    summary = f"{brief}: {summary}" if brief and brief not in summary else summary or brief
    component, version = _name(get(rec, *COMPONENT_KEYS, "repo")), get(rec, *VERSION_KEYS)
    earlier = None
    if not summary and version is not None:
        summary = f"released {component or 'a new version'} {version}"
        earlier = next((c.after for c in reversed(bundle.changes) if c.component == component and c.after), None)
    summary = summary or _all_text(rec)
    moved = _OLD_TO_NEW.match(inline) or _FROM_TO.search(summary)
    cid = _clean(get(rec, *CHANGE_ID_KEYS) or f"{_stem(relpath)}-{len(bundle.changes) + 1}")
    raw_kind = str(get(rec, "kind", "type", "change_type", "category") or "")
    files = [_clean(f) for f in as_list(get(rec, "files", "paths", "changed_files"))]
    bundle.changes.append(
        Change(
            evidence_id=eid,
            id=cid,
            ts=ts,
            ts_raw=raw,
            kind=normalise_change_kind(raw_kind, summary),
            component=component,
            summary=summary,
            author=str(get(rec, "author", "user", "actor", "by") or ""),
            scope=as_list(get(rec, "scope", "segments", "affected", "hubs", "regions", "applies_to")),
            files=files,
            diff=str(get(rec, "diff", "patch") or "") if "\n" in str(get(rec, "diff", "patch") or "") else "",
            diff_evidence_id=_str(get(rec, "diff_file", "patch_file")),
            before=_str(get(rec, "before", "old", "old_value", "from")) or (moved.group(1) if moved else earlier),
            after=_str(get(rec, "after", "new", "new_value", "to")) or (moved.group(2) if moved else _str(version)),
        )
    )


def _all_text(rec: Record) -> str:
    """A change without any description is described by its own fields, except times and long IDs."""
    parts = [str(v) for v in rec.values() if isinstance(v, str | int) and str(v).strip() and parse_ts(v)[0] is None]
    return " ".join(dict.fromkeys(p for p in parts if not re.fullmatch(r"[0-9a-f\-]{16,}", p)))[:400]


_SAYS_WHAT_HAPPENED = ("status", "impact", "summary", "description", "title", "message", "id", "event_id", "service", "vendor")


def _event(bundle: Bundle, relpath: str, eid: str, rec: Record) -> None:
    ts, raw = _ts(bundle, relpath, get(rec, "start", "started_at", "began_at", *TS_KEYS))
    if ts is None and get(rec, *_SAYS_WHAT_HAPPENED) is None:
        return  # a settings file or a sample of messages, not something that happened
    end, _ = _ts(bundle, relpath, get(rec, "end", "resolved_at", "ended_at"))
    bundle.events.append(
        ExternalEvent(
            evidence_id=eid,
            id=_clean(get(rec, "id", "event_id", "incident_id") or f"{_stem(relpath)}-{len(bundle.events) + 1}"),
            ts=ts,
            ts_raw=raw,
            end=end,
            service=_name(get(rec, "service", "provider", "vendor")),
            component=_name(get(rec, "component", "affects_component", "target", "job")),
            status=str(get(rec, "status", "impact", "severity") or ""),
            summary=str(get(rec, "summary", "description", "title", "message") or ""),
            scope=as_list(get(rec, "scope", "segments", "affected", "regions", "hubs")),
        )
    )


def _catalog(bundle: Bundle, relpath: str, eid: str, rec: Record) -> None:
    component = _name(get(rec, "component", "service", "name", "table", "job"))
    if component is None:
        bundle.problems.append(f"{eid}: catalog entry without a component, ignored")
        return
    facing = get(rec, "customer_facing", "external", "customer")
    bundle.catalog.append(
        CatalogEntry(
            evidence_id=eid,
            component=component,
            tier=_str(get(rec, "tier", "criticality", "priority")),
            customer_facing=None if facing is None else str(facing).strip().lower() in ("true", "yes", "1", "y"),
            sla=_str(get(rec, "sla", "slo", "sla_minutes")),
            impact=_str(get(rec, "business_impact", "impact", "consumers", "description")),
            owner=_str(get(rec, "owner", "team", "owned_by", "contact")),
        )
    )


def _maintenance(bundle: Bundle, relpath: str, eid: str, rec: Record) -> None:
    start, _ = _ts(bundle, relpath, get(rec, "start", "window_start", "planned_start", "from_time", "starts_at"))
    end, _ = _ts(bundle, relpath, get(rec, "end", "window_end", "planned_end", "to_time", "ends_at"))
    if start is None or end is None:
        bundle.problems.append(f"{eid}: maintenance window without start/end, ignored")
        return
    reason = str(get(rec, "reason", "description", "title") or "")
    bundle.maintenance.append(Maintenance(eid, start, end, _window_scope(bundle, eid, rec), reason))


def _window_scope(bundle: Bundle, eid: str, rec: Record) -> list[str]:
    """What a maintenance window covers. An empty list means the whole platform, and only a window that says so,
    or that has no field that could limit it, gets one."""
    named: list[str] = []
    scoped = False
    unknown: list[str] = []
    for key, value in rec.items():
        if plain_key(key) in SCOPE_KEYS:
            scoped = True
            named += [_clean(v) for v in as_list(value) if _clean(v)]
        elif plain_key(time_key(key)[0]) not in (*WINDOW_KEYS, "plannedstart", "plannedend") and value not in (None, "", [], {}):
            unknown.append(_clean(key))
    if any(n.lower() in PLATFORM_WIDE for n in named):
        return []
    if named:
        return named
    if not scoped and not unknown:
        return []
    what = f" (fields: {', '.join(unknown[:5])})" if unknown else ""
    bundle.problems.append(f"{eid}: maintenance window scope unreadable{what}; it was not used to dismiss anything")
    return [UNREAD_SCOPE]


def _incident(bundle: Bundle, relpath: str, eid: str, rec: Record) -> None:
    bundle.incidents.append(
        PastIncident(
            eid,
            _clean(get(rec, "id", "incident_id") or eid),
            str(get(rec, "summary", "title", "description") or ""),
            str(get(rec, "root_cause", "cause", "resolution") or ""),
        )
    )


_HANDLERS = {
    "alerts": _alert,
    "logs": _log_record,
    "runs": _run,
    "changes": _change,
    "events": _event,
    "maintenance": _maintenance,
    "incidents": _incident,
    "catalog": _catalog,
}


def _runs_from_logs(bundle: Bundle) -> None:
    """Without a run history, use the lines in which a scheduler or job says how a run ended."""
    last: dict[str, RunRecord] = {}
    for ln in sorted((x for x in bundle.logs if x.ts), key=lambda x: x.ts):  # type: ignore[arg-type,return-value]
        bad = ln.level in ("ERROR", "CRITICAL") and _RUN_BAD.search(ln.message)
        if not (bad or _RUN_OK.search(ln.message)) or not ln.component or ln.ts is None:
            continue
        status, prev = "failed" if bad else "success", last.get(ln.component)
        if prev and prev.status == status and prev.started_at and (ln.ts - prev.started_at).total_seconds() < SAME_RUN_SECONDS:
            continue
        run = RunRecord(ln.evidence_id, ln.component, ln.ts, None, status, ln.message[:300] if bad else "")
        bundle.runs.append(run)
        last[ln.component] = run


def _log_owner(relpath: str, text: str) -> str:
    """The one task or workflow a log file belongs to, if it names exactly one; else the file name."""
    for rx in _LOG_OWNER:
        named = {m for m in rx.findall(relpath + "\n" + text)}
        if len(named) == 1:
            return named.pop()
    return _stem(relpath)


def _parse_text_log(bundle: Bundle, relpath: str, text: str) -> int:
    default_component = _log_owner(relpath, text)
    count = headless = 0
    for i, line in enumerate(text.splitlines(), start=1):
        s = line.strip()
        stamp = _leading_time(s)
        if stamp is None:
            if count and s and len(bundle.logs[-1].context) < MAX_CONTEXT:
                bundle.logs[-1].context += f" {s}"
            elif s and not count:
                headless += 1
            continue
        ts, raw = _ts(bundle, relpath, stamp[0])
        rest = _LOG_SOURCE.sub("", s[stamp[1] :].strip(" -|]"))
        lm = _LEVEL.search(rest[:40])
        level = _level(lm.group(1)) if lm else "INFO"
        after_level = rest[lm.end() :].strip(" -|:]") if lm else rest
        if level == "INFO" and _INNER_ERROR.search(after_level):
            level = "ERROR"
        component = default_component if _THREAD_THEN_LOGGER.match(after_level) else None
        for rx, target in (
            ()
            if component
            else (
                (_KV_COMPONENT, rest),
                (_BRACKET_COMPONENT, after_level[:80]),
                (_COLON_COMPONENT, after_level),
                (_NAME_FIRST, after_level),
            )
        ):
            cm = rx.search(target)
            if cm and not _EXCEPTION_NAME.search(cm.group(1)):
                component = cm.group(1)
                break
        owner = bundle.logs[-1] if count else None
        same_moment = owner and ts and owner.ts and (ts - owner.ts).total_seconds() < 1
        if owner and same_moment and owner.level == "ERROR" and level == "INFO" and len(owner.context) < MAX_CONTEXT:
            owner.context += f" {after_level}"  # tools that log line by line put the reason right below the error
        bundle.logs.append(LogLine(f"{relpath}#L{i}", ts, raw, level, component or default_component, after_level))
        ran = exports.command(rest)
        if ran and ts:
            rec = {"id": ran[2] or f"{_stem(relpath)}-{i}", "ts": ts, "kind": "command", "summary": ran[0], "author": ran[1]}
            _change(bundle, relpath, f"{relpath}#L{i}", rec)
        count += 1
    if headless:
        bundle.problems.append(f"{relpath}: {headless} lines before the first readable time, available to search only")
    return count


def _parse_gitlog(bundle: Bundle, relpath: str, text: str) -> int:
    lines = text.splitlines()
    starts = [i for i, ln in enumerate(lines) if _GITLOG.match(ln)]
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        block = lines[start:end]
        sha = _GITLOG.match(block[0]).group(1)  # type: ignore[union-attr]
        author = next((ln[7:].strip() for ln in block if ln.startswith("Author:")), "")
        date_raw = next((ln.split(":", 1)[1].strip() for ln in block if ln.startswith(("CommitDate:", "Date:"))), None)
        ts, _ = _ts(bundle, relpath, _git_date(date_raw))
        diff_at = next((j for j, ln in enumerate(block) if ln.startswith("diff --git")), None)
        msg_lines = [ln.strip() for ln in block[1:diff_at] if ln.startswith("    ")]
        diff = "\n".join(block[diff_at:]) if diff_at is not None else ""
        files = re.findall(r"^\+\+\+ b/(\S+)", diff, re.M)
        files = files or [m.group(1).strip() for ln in block if (m := _GIT_STAT.match(ln))]
        summary = " ".join(msg_lines)[:500]
        bundle.changes.append(
            Change(
                evidence_id=f"{relpath}#L{start + 1}-L{end}",
                id=sha,
                ts=ts,
                ts_raw=date_raw,
                kind=normalise_change_kind("commit", summary),
                component=_component_from_files(files),
                summary=summary,
                author=author,
                files=files,
                diff=diff,
                diff_evidence_id=f"{relpath}#L{start + 1 + diff_at}-L{end}" if diff_at is not None else None,
            )
        )
    return len(starts)


_SECTION = re.compile(r"^---\s+(.+)$")
_SECTION_ID = re.compile(r"(?i)\b(?:MR|PR)\s*[#!](\d+)\b|\b([A-Z][A-Z0-9]*-\d+)\b")
_SECTION_COMMIT = re.compile(r"(?i)\bcommit\s+([0-9a-f]{7,40})\b|\(([0-9a-f]{7,40})\)")


def _change_sections(text: str) -> list[tuple[Record, int, int]]:
    lines = text.splitlines()
    headers = []
    for i, line in enumerate(lines):
        match = _SECTION.match(line)
        if match and _SECTION_ID.search(match[1]) and find_time(match[1]):
            headers.append(i)
    if not headers:
        return []
    out = []
    for n, start in enumerate(headers):
        end = headers[n + 1] if n + 1 < len(headers) else len(lines)
        header, body = lines[start], "\n".join(lines[start + 1 : end])
        ident = _SECTION_ID.search(header)
        commit = _SECTION_COMMIT.search(header)
        when = find_time(header)
        author = re.search(r"(?i)\bauthor:\s*([^|]+)", header)
        title = re.search(r"(?im)^\s*(?:title|subject|summary):\s*(.+)$", body)
        files = re.findall(r"^\+\+\+ b/(\S+)", body, re.M)
        cid = ident.group(0)
        sha = (commit.group(1) or commit.group(2)) if commit else ""
        summary = " ".join(filter(None, (sha, title.group(1).strip() if title else "")))
        rec = {
            "id": cid,
            "ts": header[when[2] : when[3]],
            "summary": summary or header,
            "author": author.group(1).strip() if author else "",
            "files": files,
            "diff": body if files else "",
        }
        out.append((rec, start + 1, end))
    return out


def _git_date(raw: str | None) -> str | None:
    if not raw:
        return None
    for fmt in ("%a %b %d %H:%M:%S %Y %z", "%Y-%m-%d %H:%M:%S %z"):
        try:
            return datetime.strptime(raw, fmt).isoformat()
        except ValueError:
            continue
    return raw


def _attach_diffs(bundle: Bundle, gw: ReadOnlyGateway, diffs: list[tuple[str, str]]) -> None:
    for relpath, text in diffs:
        n_lines = len(text.splitlines())
        eid = gw.store.line_id(relpath, 1, n_lines)
        stem = PurePosixPath(relpath).stem.lower()
        target = next(
            (
                c
                for c in bundle.changes
                if (c.diff_evidence_id and PurePosixPath(c.diff_evidence_id).name.lower() == PurePosixPath(relpath).name.lower())
                or (c.id and len(c.id) >= 4 and (c.id.lower() in stem or stem in c.id.lower()))
            ),
            None,
        )
        files = re.findall(r"^\+\+\+ b/(\S+)", text, re.M)
        if target is None:
            date_m = re.search(r"^Date:\s*(.+)$", text, re.M)
            ts, raw = _ts(bundle, relpath, _git_date(date_m.group(1).strip()) if date_m else None)
            subject = re.search(r"^Subject:\s*(.+)$", text, re.M)
            target = Change(
                evidence_id=eid,
                id=PurePosixPath(relpath).stem,
                ts=ts,
                ts_raw=raw,
                kind="commit",
                component=_component_from_files(files),
                summary=re.sub(r"^\[PATCH[^\]]*\]\s*", "", subject.group(1).strip())
                if subject
                else f"diff {PurePosixPath(relpath).name}",
                files=files,
            )
            bundle.changes.append(target)
        target.diff = text
        target.diff_evidence_id = eid
        if not target.files:
            target.files = files
        if not target.component:
            target.component = _component_from_files(files)


def _component_from_files(files: list[str]) -> str | None:
    """The file's name, or its folder's when the name says nothing, as in jobs/orders_load/main.py."""
    if not files:
        return None
    path = PurePosixPath(files[0])
    if path.stem.lower() in _PLAIN_FILE_NAMES and len(path.parts) > 1:
        return path.parts[-2]
    return path.stem


def _name_after_tables(bundle: Bundle, built: dict[str, list[str]]) -> None:
    """A commit to 03_revenue.sql is about the table that the file builds, or the job that fills this table."""
    nodes = {norm(n): n for edge in bundle.lineage for n in edge[:2]}
    jobs = {norm(r.job) for r in bundle.runs}
    for change in bundle.changes:
        if not change.files or norm(change.component) in nodes:
            continue
        path = change.files[0]
        tables = next((t for rel, t in built.items() if rel == path or rel.endswith(f"/{path}")), [])
        table = next((norm(t) for t in tables if norm(t) in nodes), None)
        if table:
            fill = {norm(up) for up, down in (edge[:2] for edge in bundle.lineage) if norm(down) == table} & jobs
            change.component = nodes[fill.pop() if len(fill) == 1 else table]


def _parse_lineage(
    bundle: Bundle, gw: ReadOnlyGateway, relpath: str, text: str, records: list[tuple[Record, int | None]]
) -> None:
    obj: Any
    try:
        obj = raw_structure(relpath, text) if not relpath.lower().endswith((".csv", ".jsonl")) else None
    except (json.JSONDecodeError, ValueError):
        obj = None
    edges: list[tuple[str, str]] = []
    if isinstance(obj, dict) and isinstance(obj.get("nodes"), list):
        for node in obj["nodes"]:
            if isinstance(node, dict):
                name = str(get(node, "name", "id", "node"))
                edges += [(u, name) for u in as_list(get(node, "upstream", "inputs", "depends_on", "parents"))]
                edges += [(name, d) for d in as_list(get(node, "downstream", "outputs", "children"))]
    if isinstance(obj, dict) and isinstance(obj.get("nodes"), dict):  # {orders: {upstream: [raw_orders]}}
        for name, node in obj["nodes"].items():
            if isinstance(node, dict):
                edges += [(u, str(name)) for u in as_list(get(node, "upstream", "inputs", "depends_on", "parents"))]
                edges += [(str(name), d) for d in as_list(get(node, "downstream", "outputs", "children"))]
    edge_records = obj.get("edges") if isinstance(obj, dict) and isinstance(obj.get("edges"), list) else None
    if edge_records is not None:
        records = [(e, None) for e in edge_records if isinstance(e, dict)]
    for rec, _ in records:
        u = get(rec, "from", "source", "upstream", "parent")
        d = get(rec, "to", "target", "downstream", "child")
        if u is not None and d is not None:
            for uu in as_list(u):
                for dd in as_list(d):
                    edges.append((uu, dd))
    if not edges and isinstance(obj, dict):
        for node, ups in obj.items():
            if isinstance(ups, list | str) and node not in ("edges", "nodes"):
                edges += [(u, str(node)) for u in as_list(ups)]
    eid = gw.store.line_id(relpath, 1, max(1, len(text.splitlines())))
    for u, d in edges:
        bundle.lineage.append((_clean(u), _clean(d), eid))


def _parse_arrow_lineage(bundle: Bundle, relpath: str, text: str) -> None:
    for i, line in enumerate(text.splitlines(), start=1):
        nodes = [n.strip() for n in line.split("->") if n.strip()]
        for u, d in zip(nodes, nodes[1:], strict=False):
            bundle.lineage.append((u, d, f"{relpath}#L{i}"))


def _choose_signal(bundle: Bundle, gw: ReadOnlyGateway, candidates: list[tuple[int, str, Any]]) -> None:
    candidates.sort(key=lambda c: (c[0], c[1]))
    if not candidates and len(bundle.alerts) <= 1:
        candidates = _lone_notifications(bundle, gw) or _reports(bundle, gw)
    for _, eid, rec in candidates:
        signal = _signal_from(bundle, eid, rec)
        if signal is not None:
            bundle.signal = signal
            return
    if bundle.alerts:
        first = sorted(bundle.alerts, key=lambda a: (a.over, a.fired_at is None, a.fired_at or _EPOCH0))[0]
        bundle.problems.append(f"no signal file; using earliest alert {first.evidence_id} as the signal")
        bundle.signal = Signal(
            evidence_id=first.evidence_id,
            kind="job_failure" if first.component and _FAILURE_WORDS.search(f"{first.name} {first.message}") else "error_alert",
            observed_at=first.fired_at,
            observed_at_raw=first.fired_at_raw,
            component=first.component,
            message=first.message,
            name=first.name,
        )


_NOTIFICATION = ("alert", "alarm", "page", "incident", "notif", "event", "webhook", "message", "ticket")


def _lone_notifications(bundle: Bundle, gw: ReadOnlyGateway) -> list[tuple[int, str, Any]]:
    """Files that hold one single object and are named like a notification, however their tool nests the fields."""
    out: list[tuple[int, str, Any]] = []
    for note in bundle.files:
        if note.kind in ("alerts", "unknown", "events", "incidents") and any(w in note.path.lower() for w in _NOTIFICATION):
            obj = _whole(note.path, gw.read_text(note.path))
            if isinstance(obj, dict) and (get(_with_nested(obj), "root_cause", "resolution") is None):
                out.append((2, _rid(gw, note.path, obj, None, 0), obj))
    return out


_PROSE = ("", ".txt", ".md", ".eml", ".msg", ".text")


def _reports(bundle: Bundle, gw: ReadOnlyGateway) -> list[tuple[int, str, Any]]:
    """Without an alert, the text that reads most like someone reporting a problem."""
    found = []
    for note in bundle.files:
        path = PurePosixPath(note.path.lower())
        if note.kind in ("unknown", "logs") and path.suffix in _PROSE and not any(w in path.name for w in _NOT_A_TICKET):
            text = gw.read_text(note.path)
            strength = prose.report_strength(text)
            if not strength and note.kind == "logs" and prose.last_message(text) and not _LEVEL.search(text):
                strength = 1  # a conversation without any of the usual words is still people talking about something
            if strength and not (note.kind == "logs" and strength < 6 and len(text.splitlines()) > 60):
                found.append((note.kind == "logs" and strength < 6, -strength, note.path, text))
    return [(2, path, text) for _, _, path, text in sorted(found)[:1]]


def _signal_from(bundle: Bundle, eid: str, rec: Any) -> Signal | None:
    if isinstance(rec, str):
        m = re.search(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?(Z|[+-]\d{2}:?\d{2})?", rec)
        styles = bundle.time_styles.get(eid, (None, False))
        when = prose.last_message(rec, styles[1]) or (m.group(0) if m else prose.reported_at(rec, styles[1]))
        ts, raw = _ts(bundle, eid, when)
        return Signal(eid, "error_alert", ts, raw, message=rec.strip()[:1000], name="text signal", free_text=True)
    if not isinstance(rec, dict):
        return None
    if rec.get("text_signal"):
        ts, raw = _ts(bundle, eid, rec.get("observed_at"))
        name = str(rec.get("name") or "text signal")
        return Signal(eid, "error_alert", ts, raw, message=str(rec["text_signal"])[:1000], name=name, free_text=True)
    rec = _with_nested(rec)
    ts, raw = _ts(
        bundle,
        eid,
        get(rec, "observed_at", "fired_at", "triggered_at", "startsat", "starts_at", "raised_at", *TS_KEYS, *SIGNAL_TS_KEYS),
    )
    value = as_float(get(rec, "value", "observed", "current", "observed_value"))
    metric = _name(get(rec, "metric", "metric_name", "kpi", "series"))
    status = str(get(rec, "status", "state", "result") or "").lower()
    kind_raw = str(get(rec, "kind", "type", "signal_type", "alert_type") or "").lower()
    if "fail" in kind_raw or (status in ("fail", "failed", "failure", "error") and value is None):
        kind = "job_failure"
    elif value is not None and metric:
        kind = "metric"
    elif "error" in kind_raw or "log" in kind_raw:
        kind = "error_alert"
    else:
        kind = "metric" if value is not None else "other"
    component = _name(formats.dbt_name(rec["unique_id"]) if rec.get("unique_id") else get(rec, *COMPONENT_KEYS))
    message = str(
        get(rec, "message", "description", "summary", "error", "short_description")
        or (rec.get("details") if isinstance(rec.get("details"), str) else "")
    )
    title = _clean(
        get(rec, "title", "monitor_name", "name", "alert_type", "id")
        or (rec.get("alert") if isinstance(rec.get("alert"), str) else "signal")
    )
    if kind == "other" and component and _FAILURE_WORDS.search(f"{title} {message}"):
        kind = "job_failure"
    condition = str(get(rec, "direction", "condition", "operator", "comparison") or "").lower()
    direction = None
    if any(w in condition for w in ("drop", "below", "<", "less", "decrease", "low")):
        direction = "drop"
    elif any(w in condition for w in ("rise", "above", ">", "more", "increase", "high", "spike")):
        direction = "rise"
    return Signal(
        evidence_id=eid,
        kind=kind,
        observed_at=ts,
        observed_at_raw=raw,
        component=component,
        metric=metric or (_name(get(rec, "name")) if kind == "metric" else None),
        segment=_name(get(rec, *SEGMENT_KEYS)),
        value=value,
        threshold=as_float(get(rec, "threshold", "slo", "sla", "target", "limit")),
        direction=direction,
        message=message,
        name=title,
    )


def _with_nested(rec: Record) -> Record:
    """Add the leaves of nested objects under their own names, without hiding anything at the top level."""
    out = dict(rec)

    def walk(node: Any, depth: int) -> None:
        for k, v in node.items():
            if isinstance(v, dict) and depth < 4:
                label = _first_text(v, "name", "summary", "id") if str(k).lower() in COMPONENT_KEYS else None
                if label and not isinstance(out.get(k), str):
                    out[k] = label
                    v = {a: b for a, b in v.items() if b != label}
                walk(v, depth + 1)
            elif not isinstance(v, dict | list):
                out.setdefault(k, v)

    walk({k: v for k, v in rec.items() if isinstance(v, dict)}, 0)
    return out


def _first_text(node: Record, *names: str) -> str | None:
    return next((str(node[n]) for n in names if isinstance(node.get(n), str) and node[n]), None)


def normalise_change_kind(raw: str, summary: str) -> str:
    r = raw.lower().strip()
    for kind, words in CHANGE_KIND_WORDS.items():
        if r == kind or any(r.startswith(w) for w in words if len(w) > 2):
            return kind
    text = f"{r} {summary.lower()}"
    for kind, words in CHANGE_KIND_WORDS.items():
        if any(re.search(rf"\b{re.escape(w)}", text) for w in words):
            return kind
    return "other"


def _level(raw: str) -> str:
    r = raw.upper()
    return {"WARNING": "WARN", "ERR": "ERROR", "FATAL": "CRITICAL", "SEVERE": "CRITICAL", "NOTICE": "INFO"}.get(r, r)


def _stem(relpath: str) -> str:
    return PurePosixPath(relpath).stem


def _str(v: Any) -> str | None:
    return None if v is None or v == "" else str(v)


def _clean(value: Any) -> str:
    """An ID or name from a bundle as one line: these end up in reports, patches and SQL comments."""
    return _UNPRINTABLE.sub(" ", str(value)).strip()


def _name(value: Any) -> str | None:
    return None if value is None else _clean(value) or None
