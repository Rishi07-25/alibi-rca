"""Read the many ways in which people and tools write a time.

``timeutil.parse_ts`` handles the usual formats and calls this module for the rest: day-first and month-first dates,
month names, 12-hour clocks, two-digit years as in Spark logs, and zone names such as EDT or AEST.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Where an abbreviation has several meanings, the first place in this list wins. The offsets come from the zone database.
_PLACES = ("America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "Asia/Calcutta", "Europe/London")
_PLACES += ("Europe/Paris", "Europe/Athens", "Australia/Sydney", "Asia/Tokyo", "Asia/Seoul", "Asia/Hong_Kong", "Africa/Nairobi")
_PLACES += ("Africa/Johannesburg", "Africa/Lagos", "Pacific/Auckland", "Asia/Jakarta", "Asia/Manila", "Australia/Perth")
_PLACES += ("America/Halifax", "America/Anchorage", "Asia/Karachi", "Europe/Moscow")
_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}

_CLOCK = r"(?P<h>\d{1,2})[:.h](?P<mi>\d{2})(?::(?P<s>\d{2})(?:[.,]\d+)?)?\s?(?P<ap>[AaPp]\.?[Mm]\.?)?"
_MON = r"(?P<mon>[A-Za-z][a-z]{2})[a-z]{0,6}\.?"
_ZONE = r"(?:\s*\(?(?P<z>Z|UTC[+-]\d{1,2}(?::?\d{2})?|[+-]\d{2}:?\d{2}|[A-Z]{3,5})\b\)?)?"
_SHAPES = (
    rf"(?P<y>\d{{4}})[-/.](?P<m>\d{{1,2}})[-/.](?P<d>\d{{1,2}})(?:[T,]?\s*{_CLOCK})?",
    rf"(?P<a>\d{{1,2}})[/.\-](?P<b>\d{{1,2}})[/.\-](?P<y>\d{{4}})(?:,?\s+{_CLOCK})?",
    rf"(?P<y2>\d{{2}})/(?P<m>\d{{2}})/(?P<d>\d{{2}})\s+{_CLOCK}",
    rf"{_MON}\s+(?P<d>\d{{1,2}}),?\s+{_CLOCK}\s+(?P<y>\d{{4}})",
    rf"{_MON}\s+(?P<d>\d{{1,2}}),?\s+(?P<y>\d{{4}})(?:,?\s+(?:at\s+)?{_CLOCK})?",
    rf"(?P<d>\d{{1,2}})[\s\-]{_MON}[\s\-,]+(?P<y>\d{{4}})(?:,?\s+(?:at\s+)?{_CLOCK})?",
)
_FIND = tuple(re.compile(rf"(?<![\w./:-]){shape}{_ZONE}(?![\w/])") for shape in _SHAPES)
_NUMERIC_DATE = re.compile(r"(?<![\d./-])(\d{1,2})[/.\-](\d{1,2})[/.\-]\d{4}(?!\d)")
_STATED_ZONE = re.compile(
    r"(?i:\b(?:times?|timestamps?|clock|timezone|tz)\b)[^\n()]{0,30}?\b(UTC[+-]\d{1,2}(?::?\d{2})?|[A-Z][a-z]+/[A-Z][A-Za-z_]+|[A-Z]{3,5})\b"
)


@lru_cache(maxsize=1)
def _abbreviations() -> dict[str, timezone]:
    out: dict[str, timezone] = {"UTC": UTC, "GMT": UTC, "Z": UTC}
    for place in _PLACES:
        try:
            zone = ZoneInfo(place)
        except (ZoneInfoNotFoundError, OSError):  # a slim system without the zone database reads fewer names
            continue
        for month in (1, 7):
            moment = datetime(2026, month, 1, tzinfo=zone)
            name, offset = moment.tzname(), moment.utcoffset()
            if name and name.isalpha() and offset is not None:
                out.setdefault(name, timezone(offset))
    return out


def zone_named(name: str | None) -> tzinfo | None:
    """UTC+3, +05:00, EDT or Europe/London as a time zone, or None when it is not a zone."""
    if not name:
        return None
    m = re.fullmatch(r"(?:UTC)?([+-])(\d{1,2}):?(\d{2})?", name)
    if m:
        minutes = int(m.group(2)) * 60 + int(m.group(3) or 0)
        return timezone(timedelta(minutes=minutes if m.group(1) == "+" else -minutes)) if minutes <= 840 else None
    if "/" in name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            return None
    return _abbreviations().get(name)


def stated_zone(text: str) -> tzinfo | None:
    """The zone that a file declares for all its times, as in "(times EEST, UTC+3)". None when it names none or several."""
    zones = [z for z in (zone_named(m.group(1)) for m in _STATED_ZONE.finditer(text[:200_000])) if z is not None]
    now = datetime(2026, 7, 1)
    offsets = {z.utcoffset(now.replace(tzinfo=z)) for z in zones}
    return zones[0] if len(offsets) == 1 else None


def month_first(text: str) -> bool:
    """True when a file writes 12/31/2026, judged by all its dates: some second number is above 12, and no first one is."""
    pairs = [(int(a), int(b)) for a, b in _NUMERIC_DATE.findall(text[:200_000])]
    return any(b > 12 for _, b in pairs) and not any(a > 12 for a, _ in pairs)


def find_time(text: str, us_dates: bool = False) -> tuple[datetime, bool, int, int] | None:
    """The first date in a text as (datetime, zone_is_known, start, end). Without a zone the datetime is naive."""
    best = None
    for rx in _FIND:
        m = rx.search(text)
        while m is not None:
            dt = _build(m, us_dates)
            if dt is not None:
                if best is None or m.start() < best[0].start():
                    best = (m, dt)
                break
            m = rx.search(text, m.start() + 1)
    if best is None:
        return None
    m, dt = best
    zone = zone_named(m.group("z"))
    end = m.end() if zone is not None or not m.group("z") else m.start("z")
    return (dt.replace(tzinfo=zone) if zone else dt), zone is not None, m.start(), end


def _build(m: re.Match[str], us_dates: bool) -> datetime | None:
    g = m.groupdict()
    if g.get("a"):
        a, b = int(g["a"]), int(g["b"])
        day, month = (b, a) if b > 12 or (us_dates and a <= 12) else (a, b)
    else:
        month = _MONTHS.get(g["mon"].lower(), 0) if g.get("mon") else int(g["m"])
        day = int(g["d"])
    year = int(g["y"]) if g.get("y") else 2000 + int(g["y2"])
    hour, minute, second = (int(g.get(k) or 0) for k in ("h", "mi", "s"))
    half = (g.get("ap") or "").lower()[:1]
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "p" else 0)
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def read_time(text: str, us_dates: bool = False) -> tuple[datetime, bool] | None:
    """A value that is a time and nothing else. A weekday in front and brackets around it are fine."""
    if len(text) > 60 or not any(c.isdigit() for c in text):
        return None
    found = find_time(text, us_dates)
    if found is None:
        return None
    dt, known, start, end = found
    before, after = text[:start].strip(" ([,."), text[end:].strip(" )],.")
    if after or (before and not re.fullmatch(r"[^\W\d]{2,10}", before)):
        return None
    return dt, known
