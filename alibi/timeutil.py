"""Timestamp parsing and normalisation to UTC. Original strings are always kept by callers."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from email.utils import parsedate_to_datetime

from alibi.clock import read_time

_EPOCH = re.compile(r"^\d{10}(\.\d+)?$|^\d{13}$")
_OFFSET_SUFFIX = re.compile(r"\s*(UTC|GMT|Z)$", re.IGNORECASE)
# Only unambiguous zone names. Abbreviations such as CST or BST mean different offsets in different countries.
_NAMED_ZONES = {"UTC": UTC, "GMT": UTC, "Z": UTC}
_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y/%m/%d %H:%M:%S",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d-%b-%Y %H:%M:%S",
    "%Y-%m-%d",
)

# A numeric offset after a time of day, with or without a space. A year after a dash is not an offset.
_TIME_OFFSET = re.compile(r"(?P<time>\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?)\s*(?P<sign>[+-])(?P<hh>\d{2}):?(?P<mm>\d{2})$")
_FRACTION = re.compile(r"(\d{2}:\d{2}:\d{2})\.\d+")
# Times outside these years are broken or placeholders, and date arithmetic on them overflows.
_YEARS = range(1900, 9999)

# A leading timestamp in a log line: ISO-like, with optional fraction and zone.
LEADING_TS = re.compile(
    r"^\[?(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?(?:\s?(?:Z|[+-]\d{2}:?\d{2}|UTC|GMT))?)\]?"
)


def parse_ts(value: object, default_tz: tzinfo = UTC, us_dates: bool = False) -> tuple[datetime | None, bool]:
    """Return (utc datetime, zone_was_assumed). None when the value is not a timestamp.

    ``us_dates`` reads 04/05/2026 as April 5. The loader sets it for files whose other dates only make sense that way."""
    try:
        dt, assumed = _parse(value, default_tz, us_dates)
    except (ValueError, OverflowError, OSError):  # infinity, a huge epoch, an offset that leaves the calendar
        return None, False
    if dt is None or dt.year not in _YEARS:
        return None, False
    return dt, assumed


def _parse(value: object, default_tz: tzinfo, us_dates: bool) -> tuple[datetime | None, bool]:
    if value is None:
        return None, False
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=default_tz).astimezone(UTC), True
        return value.astimezone(UTC), False
    if isinstance(value, int | float) and not isinstance(value, bool):
        return _from_epoch(float(value)), False
    text = str(value).strip()
    if not text:
        return None, False
    if _EPOCH.match(text):
        return _from_epoch(float(text)), False
    zone: tzinfo | None = None
    m = _OFFSET_SUFFIX.search(text)
    if m and not re.search(r"[+-]\d{2}:?\d{2}$", text):
        zone = _NAMED_ZONES[m.group(1).upper()]
        text = text[: m.start()].strip()
    candidate = text.replace(",", ".")
    try:
        dt = datetime.fromisoformat(candidate)
    except ValueError:
        dt = None if us_dates else _strptime(candidate)
        if dt is None:  # mail and patch files: Wed, 21 Oct 2026 05:31:00 +0000
            other = read_time(str(value).strip(), us_dates)
            if other is not None:
                dt, zone = other[0], None
            else:
                try:
                    dt = parsedate_to_datetime(text)
                except (TypeError, ValueError, IndexError):
                    return None, False
    if dt.tzinfo is None:
        if zone is not None:
            return dt.replace(tzinfo=zone).astimezone(UTC), False
        return dt.replace(tzinfo=default_tz).astimezone(UTC), True
    return dt.astimezone(UTC), False


def _strptime(text: str) -> datetime | None:
    """The other known layouts. Only the fraction of a second is dropped; a numeric offset is kept."""
    offset = None
    if m := _TIME_OFFSET.search(text):
        delta = timedelta(hours=int(m["hh"]), minutes=int(m["mm"]))
        offset = timezone(-delta if m["sign"] == "-" else delta)
        text = text[: m.start()] + m["time"]
    text = _FRACTION.sub(r"\1", text)
    for fmt in _FORMATS:
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=offset)
        except ValueError:
            continue
    return None


def _from_epoch(x: float) -> datetime:
    if x > 1e12:
        x /= 1000.0
    return datetime.fromtimestamp(x, tz=UTC)


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z") if dt else None


_DIGITS = re.compile(r"\d+")


def template(message: str) -> str:
    """A log message with its numbers blanked, so repeats of the same message compare equal."""
    return _DIGITS.sub("#", message)[:120]
