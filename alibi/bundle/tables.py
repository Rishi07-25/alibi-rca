"""Understand a table by what its columns hold, whatever language or tool named them.

A column of times, a column of outcomes, a column of sentences and a column of numbers say what a table is even when it
calls them "utfort", "Fecha" or "Assigned to". Nothing here looks at a column's meaning in a dictionary: the profile
only counts. The loader uses it when neither the file name nor the column names were enough.
"""

from __future__ import annotations

import re
from collections import Counter
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from alibi.bundle.parse import Record, as_float
from alibi.clock import find_time, zone_named
from alibi.timeutil import parse_ts

OUTCOMES = {"success", "succeeded", "successful", "ok", "passed", "pass", "completed", "complete", "done", "finished"}
OUTCOMES |= {
    "failed",
    "failure",
    "fail",
    "error",
    "errored",
    "timeout",
    "timed_out",
    "aborted",
    "killed",
    "cancelled",
    "canceled",
}
OUTCOMES |= {"running", "queued", "skipped", "retrying", "up_for_retry", "upstream_failed", "warn", "warning", "partial"}
_SAMPLE = 400
_ID = re.compile(r"^(?=.*\d)[A-Za-z]{0,10}[-_#]?[\w.\-]{2,40}$")
_HEADER_ZONE = re.compile(r"^(.*?)\s*[\(\[]([A-Z]{3,5}|UTC[+-]\d{1,2}(?::?\d{2})?)[\)\]]$")
_SHORT_DATE = re.compile(r"^\d{1,2}-[A-Za-z]{3}-\d{2}$")
_VERSION = re.compile(r"^(?:[A-Za-z][\w\-]*[-_ ])?v?\d+\.\d+(?:\.\d+)?[\w.\-+]*$")
_PERSON = re.compile(r"^(?:[a-z]{1,3}\.[a-z\-]{2,}|[A-Z][\w\-]+ [A-Z][\w\-]+|<[A-Z_]+_\d+>|[\w.\-]+@[\w.\-]+)$")
_WHO = re.compile(r"(?i)(?:^|[\s_])(?:by|who|author|user|owner|reporter|actor|assignee|assigned to|av|von|por|par)$")
_SEPARATED = re.compile(r"\s*\|\s*")
_GAP = re.compile(r"\S+(?: \S+)*")
MIN_WORDS = 2.2  # a column whose cells average more words than this holds sentences


@dataclass
class Profile:
    """What each column holds, by name."""

    times: list[str] = field(default_factory=list)
    numbers: list[str] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)  # few distinct values, repeated
    outcomes: list[str] = field(default_factory=list)
    sentences: list[str] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)  # a different short code in every row
    versions: list[str] = field(default_factory=list)  # 2.4.1, or a name that ends in it
    people: list[str] = field(default_factory=list)  # j.doe, Jane Doe
    distinct: dict[str, int] = field(default_factory=dict)
    rows: int = 0

    def kind(self) -> str | None:
        if not self.times or self.rows < 2:
            return None
        if self.outcomes and (self.labels or self.ids):
            return "runs"
        if self.sentences and self.rows <= 2000:
            return "changes"
        if self.numbers and self.rows > 3:
            return "metrics"
        if self.versions and self.rows <= 500:
            return "changes"
        return None


def profile(records: list[Record], us_dates: bool = False) -> Profile:
    out = Profile(rows=len(records))
    if not records:
        return out
    step = max(1, len(records) // _SAMPLE)
    rows = records[::step]
    for name in dict.fromkeys(k for r in rows[:50] for k in r):
        cells = [r.get(name) for r in rows]
        cells = [c for c in cells if c not in (None, "") and not isinstance(c, dict | list | bool)]
        if len(cells) * 2 < len(rows):
            continue
        texts = [str(c).strip() for c in cells]
        distinct = out.distinct[name] = len(set(texts))
        if _share(texts, lambda t: _is_time(t, us_dates)) >= 0.9:
            out.times.append(name)
        elif _share(texts, lambda t: t.lower().replace(" ", "_") in OUTCOMES) >= 0.9:
            out.outcomes.append(name)
        elif _share(texts, lambda t: number(t) is not None and not _is_code(t)) >= 0.9:
            if not _is_counter(texts):
                out.numbers.append(name)
        elif sum(len(t.split()) for t in texts) / len(texts) >= MIN_WORDS and distinct * 2 > len(texts):
            out.sentences.append(name)
        elif _share(texts, lambda t: bool(_VERSION.search(t))) >= 0.9:
            out.versions.append(name)
        elif distinct == len(texts) and _share(texts, lambda t: bool(_ID.match(t))) >= 0.9:
            out.ids.append(name)
        elif _WHO.search(str(name)) or _share(texts, lambda t: bool(_PERSON.match(t))) >= 0.9:
            out.people.append(name)
        else:
            out.labels.append(name)
    return out


_CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?")


def number(value: Any) -> float | None:
    """A number, or a time of day as hours since midnight, such as when a file came in."""
    m = _CLOCK.fullmatch(str(value).strip()) if value is not None else None
    return int(m[1]) + int(m[2]) / 60 + int(m[3] or 0) / 3600 if m else as_float(value)


def named_columns(kind: str, p: Profile) -> dict[str, str]:
    """The loader's own field name for each column it needs, as {field: column}."""
    out: dict[str, str] = {}
    if p.times:
        out["ts"] = p.times[0]
        if kind == "changes":  # a change counts from when it was done, which tools write after when it was planned
            out["ts"] = p.times[-1] if len(p.times) > 1 else p.times[0]
        elif len(p.times) > 1:
            out["ended_at"] = p.times[-1]
    if kind == "runs":
        out["status"] = p.outcomes[0]
        if p.labels:
            out["job"] = p.labels[0]
        if p.sentences:
            out["error"] = p.sentences[-1]
    elif kind == "changes":
        if p.ids:
            out["id"] = p.ids[0]
        if p.sentences:
            out["summary"] = p.sentences[-1]
        if p.versions:
            out["version"] = p.versions[-1]
        if p.labels:  # the column with the most different values says most about what was changed
            out["component"] = max(reversed(p.labels), key=lambda name: p.distinct.get(name, 0))
        if p.people:
            out["author"] = p.people[0]
    return out


def with_start(rec: Record, times: list[str]) -> Record:
    """Work that is not finished has no end time yet, so it counts from its start."""
    last = next((rec.get(t) for t in reversed(times) if rec.get(t) not in (None, "")), None)
    return rec | {times[-1]: last} if last is not None and rec.get(times[-1]) in (None, "") else rec


def fill(rec: Record, columns: dict[str, str]) -> Record:
    """The record with the loader's field names added. Nothing the record already says is replaced."""
    have = {str(k).lower() for k in rec}
    return rec | {name: rec.get(col) for name, col in columns.items() if name not in have and rec.get(col) not in (None, "")}


def zoned(records: list[tuple[Record, int | None]]) -> list[tuple[Record, int | None]]:
    """A header such as "Closed (EDT)" gives the zone of the whole column, so each value gets it."""
    if not records:
        return records
    renames = {}
    for name in records[0][0]:
        m = _HEADER_ZONE.match(str(name))
        if m and m.group(1) and zone_named(m.group(2)) is not None:
            renames[name] = (m.group(1), m.group(2))
    out = []
    for rec, line in records:
        new: Record = {}
        for k, v in rec.items():
            if isinstance(v, str) and _SHORT_DATE.fullmatch(v.strip()):
                with suppress(ValueError):
                    v = datetime.strptime(v.strip(), "%d-%b-%y").date().isoformat()
            if k in renames:
                k, zone = renames[k]
                v = f"{v} {zone}" if v and find_time(str(v)) else v
            new[k] = v
        out.append((new, line))
    return out


def text_tables(text: str) -> list[tuple[Record, int]]:
    """Rows of the tables that people and command-line tools write in plain text, with their line numbers.

    Two layouts: Markdown (| when | who | what |) and columns aligned with spaces under a header in capitals.
    """
    lines = text.splitlines()
    out: list[tuple[Record, int]] = []
    i = 0
    while i < len(lines):
        rows = _markdown_at(lines, i) or _aligned_at(lines, i)
        if rows:
            out += rows
            i = rows[-1][1]
        i += 1
    return out


def _markdown_at(lines: list[str], i: int) -> list[tuple[Record, int]]:
    if i + 2 >= len(lines) or lines[i].count("|") < 2 or not re.fullmatch(r"[\s|:\-]+", lines[i + 1]) or "-" not in lines[i + 1]:
        return []
    header = _SEPARATED.split(lines[i].strip().strip("|").strip())
    rows = []
    for j in range(i + 2, len(lines)):
        if "|" not in lines[j]:
            break
        cells = _SEPARATED.split(lines[j].strip().strip("|").strip())
        rows.append((dict(zip(header, cells, strict=False)), j + 1))
    return rows


def _aligned_at(lines: list[str], i: int) -> list[tuple[Record, int]]:
    head = lines[i]
    names = [(m.group(0), m.start()) for m in re.finditer(r"\S+(?: \S+)*", head)]
    if len(names) < 3 or head != head.upper() or not re.search(r"\S {2,}\S", head) or any(c.isdigit() for c in head):
        return []
    rows = []
    for j in range(i + 1, len(lines)):
        line = lines[j]
        if len(line.split()) < 3:
            break
        ends = [start for _, start in names[1:]] + [len(line) + 1]
        cells = {name: line[start:end].strip() for (name, start), end in zip(names, ends, strict=True)}
        # A cell that runs over its column would be cut in two, so the row is only used when the borders are clean.
        if any(0 < start < len(line) and line[start - 1] != " " for _, start in names[1:]):
            break
        rows.append((cells, j + 1))
    return rows


def label_columns(records: list[Record], p: Profile) -> list[str]:
    """The columns that split a table of numbers into series: together with the time, they make each row unique."""
    chosen: list[str] = []
    time = p.times[0]

    def unique() -> bool:
        seen = Counter((str(r.get(time)), *(str(r.get(c)) for c in chosen)) for r in records)
        return max(seen.values()) == 1

    for name in [*p.labels, *p.people, *p.versions]:
        if unique():
            break
        distinct = len({str(r.get(name)) for r in records})
        if distinct < len(records) and distinct <= 200:
            chosen.append(name)
    return chosen


def _share(texts: list[str], test: Any) -> float:
    return sum(1 for t in texts if test(t)) / len(texts)


def _is_time(text: str, us_dates: bool) -> bool:
    if text.isdigit() and len(text) not in (10, 13):  # a year, a count or a day number, not a time
        return False
    return parse_ts(text, us_dates=us_dates)[0] is not None


def _is_code(text: str) -> bool:
    """Numbers that name something, such as store 07."""
    return len(text) > 1 and text[0] == "0" and text.isdigit()


def _is_counter(texts: list[str]) -> bool:
    """1, 2, 3: a row number or a revision, not a measurement."""
    values = [as_float(t) for t in texts]
    return len(values) > 2 and all(
        a is not None and b is not None and b - a == 1 for a, b in zip(values, values[1:], strict=False)
    )
