"""Low-level, tolerant parsing of bundle file contents into lists of records."""

from __future__ import annotations

import csv
import io
import json
import re
from typing import Any

import yaml

from alibi.clock import zone_named
from alibi.timeutil import parse_ts

Record = dict[str, Any]


class ParseError(Exception):
    pass


def structured(relpath: str, text: str) -> tuple[list[tuple[Record, int | None]], str] | None:
    """Parse JSON / JSONL / YAML / CSV. Returns ([(record, line_no or None)], format) or None if not structured."""
    lower = relpath.lower()
    stripped = text.lstrip()
    if lower.endswith(".csv") or lower.endswith(".tsv"):
        return _csv(text, "\t" if lower.endswith(".tsv") else _delimiter(text)), "csv"
    if lower.endswith(".jsonl") or lower.endswith(".ndjson"):
        return _jsonl(text), "jsonl"
    if lower.endswith(".json") or stripped.startswith(("{", "[")):
        try:
            return _records(_loads(text)), "json"
        except json.JSONDecodeError as exc:
            lines = _jsonl_or_none(text)
            if lines is not None:
                return lines, "jsonl"
            if lower.endswith(".json"):
                raise ParseError(f"invalid JSON: {exc.msg} at line {exc.lineno}") from exc
            return None
    if lower.endswith((".yaml", ".yml")):
        try:
            return _records(load_yaml(text)), "yaml"
        except yaml.YAMLError as exc:
            raise ParseError(f"invalid YAML: {str(exc).splitlines()[0]}") from exc
    if _looks_like_csv(text):
        return _csv(text, _delimiter(text)), "csv"
    return None


_BARE_PLACEHOLDER = re.compile(r"([:\[,]\s*)(<[A-Z_]+_\d+>)(?=\s*[,}\]])")


def _loads(text: str) -> Any:
    """JSON as the gateway hands it over. Masking can put a placeholder where a bare number was, so it gets its quotes."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        repaired = _BARE_PLACEHOLDER.sub(r'\1"\2"', text)
        if repaired == text:
            raise
        return json.loads(repaired)


def _delimiter(text: str) -> str:
    """The separator of the header line: a comma, or what tools write where the comma is the decimal sign."""
    header = next((ln for ln in text.splitlines() if ln.strip()), "")
    return max(",;\t|", key=lambda d: (header.count(d), d == ","))


def load_yaml(text: str) -> Any:
    """YAML from a bundle. Aliases are refused: a few hundred bytes of them can expand to gigabytes."""
    if any(isinstance(event, yaml.AliasEvent) for event in yaml.parse(text, Loader=yaml.SafeLoader)):
        raise ParseError("YAML with aliases is not read")
    return yaml.safe_load(text)


def raw_structure(relpath: str, text: str) -> Any:
    """The parsed object itself (for lineage maps and signal objects)."""
    lower = relpath.lower()
    if lower.endswith((".yaml", ".yml")):
        return load_yaml(text)
    return _loads(text)


def _records(obj: Any) -> list[tuple[Record, int | None]]:
    if isinstance(obj, list):
        return [(r, None) for r in obj if isinstance(r, dict)]
    if isinstance(obj, dict):
        list_values = [v for v in obj.values() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)]
        if len(list_values) == 1 and len(obj) <= 3:
            return [(r, None) for r in list_values[0]]
        return [(obj, None)]
    return []


def _jsonl(text: str) -> list[tuple[Record, int | None]]:
    out: list[tuple[Record, int | None]] = []
    for i, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            obj = _loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            out.append((obj, i))
    return out


def skipped_lines(text: str, records: int) -> int:
    """How many lines of a line-per-record file gave no record."""
    return sum(1 for ln in text.splitlines() if ln.strip()) - records


def _jsonl_or_none(text: str) -> list[tuple[Record, int | None]] | None:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return None
    parsed = _jsonl(text)
    return parsed if len(parsed) >= max(1, len(lines) // 2) else None


def _csv(text: str, delimiter: str) -> list[tuple[Record, int | None]]:
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    out: list[tuple[Record, int | None]] = []
    try:
        for i, row in enumerate(reader, start=2):
            out.append(({(k or "").strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items()}, i))
    except csv.Error as exc:
        raise ParseError(f"invalid CSV: {exc}") from exc
    return out


def _looks_like_csv(text: str) -> bool:
    lines = [ln for ln in text.splitlines()[:6] if ln.strip()]
    if len(lines) < 2:
        return False
    counts = {ln.count(_delimiter(text)) for ln in lines}
    return len(counts) == 1 and next(iter(counts)) >= 2


def get(record: Record, *names: str) -> Any:
    """First present value among synonym keys, matched case-insensitively."""
    time_names = {plain_key(n) for n in names if _time_name(n)}
    if time_names:
        candidates = []
        for key, value in record.items():
            base, suffix = time_key(key)
            if suffix and plain_key(base) in time_names and value not in (None, ""):
                candidates.append(
                    (suffix != "UTC", names.index(next(n for n in names if plain_key(n) == plain_key(base))), value, suffix)
                )
        if candidates:
            _, _, value, suffix = min(candidates, key=lambda c: c[:2])
            if suffix not in ("ISO", "LOCAL") and parse_ts(value)[1]:
                return f"{value} {suffix}"
            return value
    lowered = {str(k).lower().strip(): v for k, v in record.items()}
    for name in names:
        v = lowered.get(name)
        if v not in (None, ""):
            return v
    joined = {plain_key(k): v for k, v in reversed(record.items())}  # deployedAt, DEPLOYED_AT and deployed-at are one name
    for name in names:
        v = joined.get(plain_key(name))
        if v not in (None, ""):
            return v
    return None


def plain_key(key: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def _time_name(name: Any) -> bool:
    key = plain_key(name)
    return key in {
        "ts",
        "timestamp",
        "time",
        "datetime",
        "date",
        "at",
        "start",
        "end",
        "hour",
        "window",
        "notafter",
    } or key.endswith(("time", "date", "timestamp", "at", "start", "end"))


def time_key(key: Any) -> tuple[str, str | None]:
    """Split a recognised zone suffix only from a time field name."""
    match = re.fullmatch(r"(.+)[_\-]([A-Za-z]{2,5})", str(key))
    if not match or not _time_name(match[1]):
        return str(key), None
    suffix = match[2].upper()
    return (match[1], suffix) if suffix in ("ISO", "LOCAL") or zone_named(suffix) else (str(key), None)


def get_ending(record: Record, *endings: str) -> Any:
    """First present value whose key ends in one of these words, such as EXECUTION_STATUS or state_name for "status"."""
    for ending in endings:
        bases = [time_key(k)[0] for k in record if time_key(k)[1] and plain_key(time_key(k)[0]).endswith(ending)]
        if bases and (value := get(record, *bases)) is not None:
            return value
        for k, v in record.items():
            if v not in (None, "") and not isinstance(v, dict | list) and plain_key(k).endswith(ending):
                return v
    return None


def as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip().rstrip("%").strip()
    if "," in text:
        if _THOUSANDS.fullmatch(text):  # 31,165,740.49
            text = text.replace(",", "")
        elif _DECIMAL_COMMA.fullmatch(text):  # 320.209,30 and 320209,30
            text = text.replace(".", "").replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


_THOUSANDS = re.compile(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?")
_DECIMAL_COMMA = re.compile(r"[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+),\d+")


def as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list | tuple | set):
        return [str(v) for v in value if v not in (None, "")]
    if isinstance(value, dict):
        return [str(x) for v in value.values() for x in as_list(v)]
    text = str(value)
    return [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]
