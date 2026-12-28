"""Work out how to read a changed input format, by comparing the rows before and after a contract change.

The result is a small SQL step that turns the new format back into the old one before the pipeline reads it. It is
inferred only from the two versions of the data. If a column changed in a way that these generic conversions can't
undo exactly, there is no adapter, because a guess would load wrong values.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
MAX_CODES = 50  # a column with at most this many distinct values is treated as a set of codes
SLACK = timedelta(days=2)

CODE_FIXES: tuple[tuple[str, str, Callable[[str], str]], ...] = (
    ("extra spaces removed", "TRIM({c})", str.strip),
    ("upper case", "UPPER({c})", str.upper),
    ("lower case", "LOWER({c})", str.lower),
    ("extra spaces removed, upper case", "UPPER(TRIM({c}))", lambda v: v.strip().upper()),
    ("extra spaces removed, lower case", "LOWER(TRIM({c}))", lambda v: v.strip().lower()),
)
DATE_FORMATS = (
    "%d/%m/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M:%S",
    "%d-%m-%Y %H:%M:%S",
    "%m-%d-%Y %H:%M:%S",
    "%d.%m.%Y %H:%M:%S",
    "%Y%m%d%H%M%S",
    "%Y/%m/%d %H:%M:%S",
    "%d %b %Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%m/%d/%Y %H:%M",
)


@dataclass(frozen=True)
class Adapter:
    table: str
    sql: str
    notes: tuple[str, ...]  # what each converted column needed, in words


def infer_adapter(table: str, before: str, after: str) -> tuple[Adapter | None, str]:
    """An adapter and what it does, or None and the reason there isn't one."""
    old, new = _columns(before), _columns(after)
    if not old or not new:
        return None, "one version of the data is empty"
    if not all(_IDENT.match(c) for c in [table, *old, *new]):
        return None, "a table or column name can't be used safely"
    exprs: dict[str, str] = {}
    notes: list[str] = []
    spare = [c for c in new if c not in old]
    for col, values in old.items():
        source = col
        if col not in new:
            source = next((c for c in spare if _overlap(values, new[c]) >= 0.9), "")
            if not source:
                return None, f"column {col} is gone and no new column holds the same values"
            notes.append(f"{source} read as {col}")
        expr, note = _convert(source, values, new[source])
        if expr is None:
            return None, f"column {col}: {note}"
        exprs[col] = expr
        if note:
            notes.append(f"{col}: {note}")
    if not notes:
        return None, "the format did not change, so there is nothing to convert"
    cols = ",\n".join(f'       {e} AS "{c}"' for c, e in exprs.items())
    sql = f'CREATE OR REPLACE TABLE "{table}" AS\nSELECT\n{cols}\nFROM "{table}";\n'
    return Adapter(table, sql, tuple(notes)), "; ".join(notes)


def _columns(text: str) -> dict[str, list[str]]:
    rows = list(csv.DictReader(io.StringIO(text)))
    return {str(c): [r.get(c) or "" for r in rows] for c in rows[0] if c is not None} if rows else {}


def _overlap(a: list[str], b: list[str]) -> float:
    known = set(a)
    return sum(v in known for v in b) / len(b) if b else 0.0


def _convert(source: str, old: list[str], new: list[str]) -> tuple[str | None, str]:
    """SQL that reads the new column as the old one, with a note when something had to be converted."""
    plain = f'"{source}"'
    text = f"CAST({plain} AS VARCHAR)"
    known = set(old)
    strange = [v for v in new if v and v not in known]
    if not strange:
        return plain, ""
    dates = [d for v in old if v and (d := _iso(v))]
    if dates and len(dates) >= 0.95 * sum(1 for v in old if v):
        return _convert_dates(text, dates, [v for v in new if v and _iso(v) is None])
    if len(known) <= MAX_CODES:
        for note, sql, fn in CODE_FIXES:
            if all(fn(v) in known for v in strange) and all(fn(v) == v for v in known):
                return sql.format(c=text), note
        return None, f"new codes such as {strange[0][:40]!r} have no safe match among the old ones"
    return plain, ""  # free text and identifiers are expected to hold new values


def _convert_dates(text: str, old: list[datetime], unreadable: list[str]) -> tuple[str | None, str]:
    if not unreadable:
        return text, ""
    lo, hi = min(old) - SLACK, max(old) + SLACK
    fits: dict[str, list[datetime]] = {}
    for fmt in DATE_FORMATS:
        try:
            parsed = [datetime.strptime(v.strip(), fmt) for v in unreadable]
        except ValueError:
            continue
        if all(lo <= d <= hi for d in parsed):
            fits[f"TRY_STRPTIME(TRIM({text}), '{fmt}')"] = parsed
    for divisor in (1, 1000):  # seconds, milliseconds
        if all(re.fullmatch(r"\d{9,13}", v) for v in unreadable):
            try:
                parsed = [datetime.fromtimestamp(int(v) / divisor, UTC).replace(tzinfo=None) for v in unreadable]
            except (ValueError, OverflowError, OSError):  # not a time in this unit, such as milliseconds read as seconds
                continue
            if all(lo <= d <= hi for d in parsed):
                fits[f"MAKE_TIMESTAMP(TRY_CAST({text} AS BIGINT) * {1_000_000 // divisor})"] = parsed
    if not fits:
        return None, f"dates such as {unreadable[0][:40]!r} fit no known format"
    if len({tuple(p) for p in fits.values()}) > 1:
        return None, f"dates such as {unreadable[0][:40]!r} can be read in more than one way"
    sql, _ = next(iter(fits.items()))
    return f"COALESCE(TRY_CAST({text} AS TIMESTAMP), {sql})", f"dates such as {unreadable[0][:40]!r} converted"


def _iso(value: str) -> datetime | None:
    if re.fullmatch(r"\d+", value):
        return None
    try:
        return datetime.fromisoformat(value.strip()).replace(tzinfo=None)
    except ValueError:
        return None
