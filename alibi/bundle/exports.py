"""More export layouts: search results, build servers, admin audit trails, chat, service desks, Helm and shell commands.

``formats.py`` calls the readers for structured files, ``loader.py`` the ones for plain text. As there, a layout is
recognised by its shape, and every record keeps what the tool really wrote.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, tzinfo
from typing import Any

from alibi.bundle.parse import get
from alibi.clock import find_time, zone_named

Record = dict[str, Any]
Item = tuple[str, Record, Any]

_LEVEL = re.compile(r"\b(TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERROR|CRITICAL|FATAL|SEVERE)\b|\blevel=\"?(\w+)", re.I)
_CAMEL = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])")
_READS = {"get", "list", "describe", "view", "read", "login", "logout", "search", "download", "export", "query", "token"}
_READS |= {"attach", "detach", "submit", "open", "generate"}
MAX_TEXT = 4000


# --- structured files -----------------------------------------------------------------------------------------


def is_search_result(r: Record) -> bool:
    return "_raw" in r and "_time" in r


def search_result(r: Record) -> list[Item]:
    """A row of a log search: the raw line, plus the fields that the search tool added."""
    raw = str(r["_raw"])
    m = _LEVEL.search(raw[:200])
    source = re.split(r"[/\\]", str(r.get("source") or "").strip("/"))[-1].split(".", 1)[0]
    rec = {
        "ts": r["_time"],
        "level": (m.group(1) or m.group(2)).upper() if m else "INFO",
        "component": r.get("service") or r.get("sourcetype") or source or r.get("host"),
        "message": raw,
        "host": r.get("host"),
    }
    return [("logs", rec, r)]


_STATEMENT = re.compile(
    r"(?is)^\s*(?:grant|revoke|alter|drop|truncate|undrop|comment\s+on)\b|"
    r"^\s*create\s+(?:or\s+replace\s+)?(?:secure\s+)?(?:row\s+access\s+policy|masking\s+policy|function|procedure|view|"
    r"materialized\s+view|dynamic\s+table|task|stream|pipe|stage|file\s+format|role|index|trigger|policy)\b"
)
_ON_OBJECT = re.compile(
    r"(?i)\b(?:table|view|function|procedure|task|stream|pipe|stage|policy|role|index|trigger|warehouse|database|schema|"
    r"on(?!\s+(?:all|future|table|view|function|procedure|task|stream|pipe|stage|policy|role|index|warehouse|database|schema)\b))\s+"
    r"(?:if\s+(?:not\s+)?exists\s+)?(?:all\s+tables\s+in\s+)?([A-Za-z_][\w.\"$]*)"
)


def _lower(r: Record) -> Record:
    return {str(k).lower(): v for k, v in r.items()}


def is_warehouse_query(r: Record) -> bool:
    low = _lower(r)
    return "query_text" in low and any(k.startswith(("start_time", "query_start")) for k in low)


def warehouse_query(r: Record) -> list[Item]:
    """A row of a warehouse's query history. A statement that defines something or gives a right is a change."""
    low = _lower(r)
    text, error = str(low.get("query_text") or ""), low.get("error") or low.get("error_message")
    when = next((low[k] for k in low if k.startswith(("start_time", "query_start"))), None)
    failed = bool(error) or str(low.get("execution_status") or "").lower().startswith("fail")
    who = str(low.get("user_name") or low.get("user") or "")
    m = _ON_OBJECT.search(text)
    component = m.group(1).replace('"', "").split(".")[-1] if m else None
    name = low.get("query_id")
    if failed:
        message = f"{error or 'the statement failed'}: {text[:300]}"
        return [("logs", {"ts": when, "level": "ERROR", "component": component or who, "message": message}, r)]
    if not _STATEMENT.match(text):
        return []
    rec = {"id": name, "ts": when, "author": who, "component": component, "summary": text[:MAX_TEXT]}
    return [("changes", rec, r)]


_EXPIRY = re.compile(
    r"(?i)^(?:not_?after|valid_?(?:until|to|till)|expir(?:y|es|ation|ed)|expires_?(?:at|on)|expir(?:y|ation)_?(?:date|time|at))"
)
_SUBJECT = ("common_name", "host", "name", "subject", "credential", "key_id", "account", "id")


def _expiry_column(r: Record) -> str | None:
    return next((k for k in r if _EXPIRY.match(str(k))), None)


def is_expiring(r: Record) -> bool:
    return _expiry_column(r) is not None and get(r, *_SUBJECT) is not None and get(r, "status", "message", "event") is None


def expiring(r: Record) -> list[Item]:
    """An inventory of certificates, keys or tokens. The moment one of them ends is a change that nobody makes."""
    column, name = _expiry_column(r), str(get(r, *_SUBJECT))
    if column is None or not r[column]:
        return []
    rest = ", ".join(f"{k} {v}" for k, v in r.items() if v not in (None, "", name) and k != column)
    rec = {"id": f"expiry of {name}", "ts": r[column], "component": name.split(".")[0], "kind": "credential"}
    rec["summary"] = f"the validity of {name} ended ({rest})"[:400]
    return [("changes", rec, r)]


def build_server(obj: Record) -> list[Item] | None:
    """The build list of a CI server: a number, a result and a start time in milliseconds for each build."""
    rows = obj.get("builds")
    if not isinstance(rows, list) or not any(isinstance(b, dict) and "result" in b and "timestamp" in b for b in rows):
        return None
    job = str(obj.get("fullName") or obj.get("name") or "build").rsplit("/", 1)[-1]
    out: list[Item] = []
    for b in rows:
        if isinstance(b, dict) and b.get("timestamp"):
            status = "running" if b.get("building") else str(b.get("result") or "unknown")
            out.append(("runs", {"job": job, "started_at": b["timestamp"], "status": status}, b))
    return out


def is_admin_action(r: Record) -> bool:
    return "actionName" in r and ("requestParams" in r or "userIdentity" in r)


def admin_actions(records: list[tuple[Record, int | None]]) -> list[tuple[str, Record, Any, int | None]]:
    """The audit trail of a workspace. A write says what it set, so comparing it with the write before gives the change."""
    out: list[tuple[str, Record, Any, int | None]] = []
    known: dict[str, Record] = {}
    for rec, line in sorted(records, key=lambda x: str(x[0].get("timestamp"))):
        action, asked = str(rec.get("actionName") or ""), rec.get("requestParams")
        asked = asked if isinstance(asked, dict) else {}
        who = rec.get("userIdentity")
        actor = str(who.get("email") or who.get("userName") or "") if isinstance(who, dict) else str(who or "")
        target = next((str(v) for k, v in asked.items() if re.search(r"(?i)(_id|name|path)$", str(k)) and v), "")
        base = {"ts": rec.get("event_time") or rec.get("timestamp"), "component": target or rec.get("serviceName")}
        settings = _leaves(asked)
        text = f"{rec.get('serviceName') or ''} {action} {target} by {actor}".strip()
        if _READS & {w.lower() for w in _CAMEL.findall(action)} or not settings:
            out.append(("logs", base | {"level": "INFO", "message": text}, rec, line))
            continue
        # The same thing is recognised by its ID, whatever the action is called.
        before = known.get(target, {}) if target else {}
        moved = [f"{k} from {before[k]} to {v}" for k, v in settings.items() if k in before and before[k] != v]
        moved += [f"{k} added: {v}" for k, v in settings.items() if before and k not in before]
        moved += [f"{k} removed: {v}" for k, v in before.items() if k not in settings and len(settings) >= len(before) / 2]
        detail = "; ".join(moved) if moved else "; ".join(f"{k}={v}" for k, v in settings.items())
        if target:
            known[target] = before | settings
        label = next((str(v) for k, v in settings.items() if str(k).split(".")[-1] == "name"), None)
        change = base | {
            "id": rec.get("requestId") or rec.get("eventId"),
            "kind": "config",
            "component": label or base["component"],
            "summary": f"{text}: {detail}"[:MAX_TEXT],
            "author": actor,
        }
        out.append(("changes", change, rec, line))
    return out


def _leaves(node: Any, path: str = "", depth: int = 0) -> dict[str, str]:
    """Every setting in a request, also in one that carries its settings as JSON inside a string."""
    if isinstance(node, str) and node[:1] in "{[" and depth < 6:
        try:
            node = json.loads(node)
        except ValueError:
            return {path: node}
    if isinstance(node, dict) and depth < 6:
        out: dict[str, str] = {}
        for k, v in node.items():
            out |= _leaves(v, f"{path}.{k}" if path else str(k), depth + 1)
        return out
    if isinstance(node, list) and depth < 6 and any(isinstance(v, dict) for v in node):
        out = {}
        for i, v in enumerate(node):
            out |= _leaves(v, f"{path}[{i}]", depth + 1)
        return out
    return {path: str(node)} if path and node not in (None, "") else {}


def chat(records: list[Record]) -> Record | None:
    """An exported channel. What people wrote is one report, dated by its last message."""
    rows = [r for r in records if isinstance(r.get("text"), str) and get(r, "ts", "timestamp", "date", "createdDateTime")]
    if len(rows) < 2 or len(rows) != len(records) or not all(get(r, "user", "from", "author", "username") for r in rows):
        return None
    text = "\n".join(f"{_who(r)}: {r['text']}" for r in rows)
    times = [str(get(r, "ts", "timestamp", "date", "createdDateTime")) for r in rows]
    return {"text_signal": text[:MAX_TEXT], "observed_at": max(times), "name": "chat"}


def _who(r: Record) -> str:
    who = get(r, "user", "from", "author", "username")
    return str(who.get("name") if isinstance(who, dict) else who)


def service_desk(obj: Record) -> list[Item] | None:
    """An incident of a service desk: opened at a time, described in words. Change requests are not problems."""
    rec = obj.get("result") if isinstance(obj.get("result"), dict) else obj
    assert isinstance(rec, dict)
    opened = get(rec, "opened_at", "sys_created_on", "created_at", "created", "reported_at")
    title = get(rec, "short_description", "title", "subject", "summary")
    planned = get(rec, "start_date", "work_start", "planned_start_date", "end_date", "work_end", "deployed_at", "commit")
    if not opened or not title or planned or not get(rec, "number", "ticket", "incident", "key", "id"):
        return None
    if get(rec, "metric", "value", "alertname", "deployed_at", "status_page", "impact"):
        return None
    notes = [v for v in rec.values() if isinstance(v, list)]
    said = [str(get(c, "text", "body", "comment", "value") or "") for v in notes for c in v if isinstance(c, dict)]
    text = " ".join(str(x) for x in (title, get(rec, "description", "body", "text"), *said) if x)
    name = str(get(rec, "number", "ticket", "incident", "key", "id"))
    return [("signal", {"text_signal": text[:MAX_TEXT], "observed_at": opened, "name": name}, obj)]


# --- plain text -----------------------------------------------------------------------------------------------

_HELM_ROW = re.compile(r"^(\d+)\s+([A-Z][a-z]{2} [A-Z][a-z]{2}\s+\d{1,2} [\d:]{8} \d{4})\s+(\S+)\s+(\S+)\s+(\S+)\s+(.*)$")
_HELM_DIFF = re.compile(r"\bdiff\s+revision\s+(\S+)\s+(\d+)\s+(\d+)")
_ZONE_WORD = re.compile(r"\b\d{2}:\d{2}:\d{2} ([A-Z]{3,5}|[+-]\d{2}:?\d{0,2}) \d{4}\b")


def helm_releases(text: str) -> list[tuple[Record, int, int, str]]:
    """Releases from ``helm history`` with the text of ``helm diff revision`` when it is there: (record, first, last, diff)."""
    lines = text.splitlines()
    zone = _ZONE_WORD.search(text)  # what `date` printed in the same terminal
    known = zone.group(1) if zone and zone_named(zone.group(1)) else ""
    diffs: dict[str, tuple[int, int]] = {}
    name = ""
    marks = [i for i, ln in enumerate(lines) if ln.lstrip().startswith(("$ ", "# ", "> "))] + [len(lines)]
    for start, end in zip(marks, marks[1:], strict=False):
        m = _HELM_DIFF.search(lines[start])
        if m:
            name, diffs[m.group(3)] = m.group(1), (start + 1, end)
    out = []
    for i, ln in enumerate(lines):
        row = _HELM_ROW.match(ln.strip())
        if not row:
            continue
        revision, when, status, chart, version, note = row.groups()
        first, last = diffs.get(revision, (i, i + 1))
        diff = "\n".join(lines[first:last]) if revision in diffs else ""
        moved = [x.strip() for x in diff.splitlines() if re.match(r"^[+-](?![+-])", x)]
        summary = f"released {chart} (revision {revision}, app {version}): {note}"
        rec = {
            "id": chart,
            "ts": f"{when} {known}".strip(),
            "kind": "deploy",
            "component": name or re.sub(r"-\d[\w.\-+]*$", "", chart),
            "summary": summary + (f"; {'; '.join(moved)}"[:1200] if moved else ""),
        }
        out.append((rec, i + 1, last if revision in diffs else i + 1, diff))
    return out


_COMMAND = re.compile(r"\b(?:cmd|COMMAND|command)=(.+)$")
_BY = re.compile(r"\buser=(\S+)|sudo:\s+(\S+)\s+:")
_REFERENCE = re.compile(r"\b([A-Z]{2,6}-\d{3,})\b")
_LOOKS = re.compile(
    r"(?i)(?:^|[/\s|;&])(?:cat|ls|less|more|tail|head|grep|zgrep|df|du|ps|top|uptime|who|whoami|id|date|echo|find|stat|vi|vim|"
    r"watch|ping|dig|nslookup|ssh|cd|pwd|history|man|free|netstat|ss|check_\w+)\b|--describe\b|\bdescribe\b|--list\b|"
    r"\bstatus\b|\b(?:get|logs|list|show|--version|--help)\b"
)
_WRITES = re.compile(
    r"(?i)--(?:execute|force|delete|reset|apply|set)\b|-X\s*(?:PUT|POST|DELETE|PATCH)\b|\b(?:restart|stop|start|delete|apply|rm|mv|"
    r"kill|scale|rollout|install|upgrade|truncate|drop|update|insert|set|resume|pause|backfill|clear|rerun|reload)\b"
)


def command(message: str) -> tuple[str, str, str | None] | None:
    """A command that a person ran and that can change something: (command, who, reference). Looking around is none."""
    m = _COMMAND.search(message)
    if not m or not _WRITES.search(m.group(1)) or (_LOOKS.search(m.group(1)) and not re.search(r"--execute|-X", m.group(1))):
        return None
    who, ref = _BY.search(message), _REFERENCE.search(message)
    return m.group(1).strip(), next((g for g in who.groups() if g), "") if who else "", ref.group(1) if ref else None


_MAIL_START = re.compile(r"(?m)^From \S+.* \d{4}\s*$")
_MAIL_FIELD = re.compile(r"(?m)^(Subject|Date|From):\s*(.+)$")
_SUBJECT_CODE = re.compile(r"\b[A-Z]{2,}(?:-\d+)+\b")
NOTICE_AHEAD = timedelta(days=120)


def notices(text: str) -> list[tuple[Record, int, int]]:
    """The mails of a mailbox file. A notice that names a later day takes effect then, not when it was sent."""
    starts = [m.start() for m in _MAIL_START.finditer(text)]
    if not starts or text[: starts[0]].strip():
        return []
    out = []
    for begin, end in zip(starts, [*starts[1:], len(text)], strict=True):
        head, _, body = text[begin:end].partition("\n\n")
        field = {k: v.strip() for k, v in _MAIL_FIELD.findall(head)}
        sent = find_time(field.get("Date", ""))
        if sent is None or "Subject" not in field:
            continue
        code, say = _SUBJECT_CODE.search(field["Subject"]), " ".join(body.split())
        when = _takes_effect(say, sent[0]) or field["Date"]
        rec = {"id": code.group(0) if code else field["Subject"][:60], "ts": when, "author": field.get("From", "")}
        rec["summary"] = f"{field['Subject']}: {say}"[:MAX_TEXT]
        out.append((rec, text.count("\n", 0, begin) + 1, text.count("\n", 0, end) + (not text[:end].endswith("\n"))))
    return out


def _takes_effect(say: str, sent: datetime) -> str | None:
    """The first day after the mail was sent that its text names, in the sender's own time."""
    at = 0
    while (found := find_time(say[at:])) is not None:
        day = found[0].replace(tzinfo=found[0].tzinfo or sent.tzinfo)
        if sent.tzinfo is not None and sent < day <= sent + NOTICE_AHEAD:
            return day.isoformat()
        at += found[3]
    return None


_VEVENT = re.compile(r"BEGIN:VEVENT\r?\n(.*?)END:VEVENT", re.S)
_CHANGES = re.compile(r"(?i)\b(?:change|release|deployment)s?[ _\-]*(?:calendar|schedule|window|management|board)")


def planned_changes(relpath: str, text: str) -> list[tuple[Record, int, int]]:
    """Entries of a calendar that says it is about changes. An ordinary calendar only marks days."""
    head = text.split("BEGIN:VEVENT", 1)[0]
    if "BEGIN:VCALENDAR" not in text[:200] or not _CHANGES.search(f"{relpath} {head}"):
        return []
    whole = re.search(r"X-WR-TIMEZONE:(\S+)", head)
    out = []
    for m in _VEVENT.finditer(text):
        fields = {k.split(";", 1)[0]: (k, v.strip()) for k, _, v in (ln.partition(":") for ln in m.group(1).splitlines()) if v}
        if "DTSTART" not in fields or fields.get("STATUS", ("", ""))[1] == "CANCELLED":
            continue
        key, start = fields["DTSTART"]
        named = re.search(r"TZID=([^;:]+)", key)
        when = _ical(start, named.group(1) if named else whole.group(1) if whole else None)
        if when is None:
            continue
        say = [fields[k][1].replace("\\", "") for k in ("SUMMARY", "DESCRIPTION") if k in fields]
        uid = fields.get("UID", ("", ""))[1].split("@")[0]
        rec = {"id": uid if uid and "<" not in uid else say[0][:60] if say else None, "ts": when, "summary": ": ".join(say)}
        out.append((rec, text.count("\n", 0, m.start()) + 1, text.count("\n", 0, m.end()) + 1))
    return out


def _ical(value: str, place: str | None) -> str | None:
    m = re.fullmatch(r"(\d{8})(?:T(\d{6}))?(Z?)", value)
    if not m:
        return None
    try:
        dt = datetime.strptime(m.group(1) + (m.group(2) or "000000"), "%Y%m%d%H%M%S")
    except ValueError:
        return None
    zone: tzinfo | None = zone_named("UTC") if m.group(3) else zone_named(place)
    return dt.replace(tzinfo=zone).isoformat()


_DATE8 = re.compile(r"(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])")
_TIME6 = re.compile(r"(?:[01]\d|2[0-3])[0-5]\d[0-5]\d")
_CLOCK = re.compile(r"(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?")


def joined_times(records: list[tuple[Record, int | None]]) -> list[tuple[Record, int | None]]:
    """Some tools write the date in one column and the time of day in the next. Put them together as ``started_at``."""
    if len(records) < 2 or any(find_time(str(v)) and ":" in str(v) for v in records[0][0].values()):
        return records
    sample = [rec for rec, _ in records[:50]]
    names = list(sample[0])

    def all_match(name: str, *shapes: re.Pattern[str]) -> bool:
        return any(all(rx.fullmatch(str(r.get(name) or "")) for r in sample) for rx in shapes)

    for day, clock in zip(names, names[1:], strict=False):
        day_only = all_match(day, _DATE8) or all(find_time(str(r.get(day) or "")) for r in sample)
        if day_only and all_match(clock, _TIME6, _CLOCK):
            return [
                (rec | {"started_at": f"{_day(str(rec.get(day)))} {_hms(str(rec.get(clock)))}"}, line) for rec, line in records
            ]
    return records


def _day(text: str) -> str:
    return f"{text[:4]}-{text[4:6]}-{text[6:]}" if _DATE8.fullmatch(text) else text


def _hms(text: str) -> str:
    return f"{text[:2]}:{text[2:4]}:{text[4:]}" if _TIME6.fullmatch(text) else text
