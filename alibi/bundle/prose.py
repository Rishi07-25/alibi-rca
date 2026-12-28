"""Read what people write: tickets, mails and chat messages that report a problem, and calendar files.

A report only says where to look. It becomes a free-text signal, which detection then tests against the data.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta

from alibi.clock import find_time

_TROUBLE = re.compile(
    r"(?i)\b(wrong|incorrect|missing|fewer|lower|higher|below|above|drop(?:ped|s)?|down|low|high|too (?:much|many|few|low|high)|"
    r"fail(?:s|ed|ing|ure)?|broken|stopped|stale|late|delayed|empty|duplicate[ds]?|twice|not (?:match|matching|possible|updated|there)|"
    r"doesn'?t match|do(?:es)? not (?:match|add up|agree)|can'?t|cannot|error|spike|jump(?:ed)?|please (?:check|look)|look please|"
    r"looks? (?:wrong|odd|off|low|high)|critical|breach|\d+(?:\.\d+)?\s?%)"
)
_LETTER = re.compile(r"(?m)^(?:From|To|De|Para|Subject|Reporter|Opened by|Created|Priority|Severity|Asunto|Von|An)\s*:")
_NUMBER = re.compile(r"(?<![\w.,/:-])\d{1,3}(?:[,. ]\d{3})+(?:[.,]\d+)?(?![\w/:])|(?<![\w.,/:-])\d{3,}(?:[.,]\d+)?(?![\w/:])")
MAX_REPORT = 8000


def report_strength(text: str) -> int:
    """How much a text reads like someone reporting a problem. Zero for everything else."""
    if len(text) > MAX_REPORT:
        return 0
    trouble = len({m.group(1).lower() for m in _TROUBLE.finditer(text)})
    letter = len(set(_LETTER.findall(text)))
    if _is_letter(text):  # whatever language it is written in
        trouble, letter = max(trouble, 1), max(letter, 2)
    if chat_times(text):
        trouble, letter = max(trouble, 1), max(letter, 1)
    return trouble + 2 * letter if trouble and (letter or trouble >= 3) else 0


_CHAT_LINE = re.compile(r"(?m)^\[(\d{1,2}:\d{2})(?::\d{2})?\]\s+[^\W\d_][^:\n]{1,60}:\s")


def chat_times(text: str) -> list[str]:
    """The clock times of a conversation that is written as "[hh:mm] Name: text" under one date."""
    times = _CHAT_LINE.findall(text)
    return times if len(times) >= 3 else []


def _is_letter(text: str) -> bool:
    """A mail starts with lines such as "From: ...", in any language, and one of them holds an address or its placeholder."""
    head = text.lstrip().splitlines()[:8]
    fields = [ln for ln in head if re.match(r"^[^\W\d_][\w\- ]{0,14}:\s*\S", ln)]
    return len(fields) >= 3 and any(re.search(r"\S+@\S+|<EMAIL_\d+>", ln) for ln in fields)


_MESSAGE_START = re.compile(r"^(?:\[|-{2,}\s*|\*\*|(?:Date|Sent|Fecha|Data|Datum|Enviado|Gesendet|Envoy\S+):\s*|(?=\d))")


def last_message(text: str, us_dates: bool = False) -> str | None:
    """The time of the last message, for a text that holds several. By then everything that was said was known."""
    clocks = chat_times(text)
    if clocks and (day := find_time(text.split("[", 1)[0], us_dates)) is not None:
        return f"{day[0].date().isoformat()} {clocks[-1]}"
    times = []
    for line in text.splitlines():
        m = _MESSAGE_START.match(line)
        found = find_time(line[m.end() : m.end() + 48], us_dates) if m else None
        if found and found[2] <= 5 and ":" in line[m.end() + found[2] : m.end() + found[3]]:
            times.append((found[0].replace(tzinfo=None), line[m.end() + found[2] : m.end() + found[3]]))
    return max(times)[1] if len(times) >= 2 else None


def reported_at(text: str, us_dates: bool = False) -> str | None:
    """The first complete time in the text, which is when it was sent. A date alone is used when there is no time."""
    date_only = None
    at = 0
    while (found := find_time(text[at:], us_dates)) is not None:
        dt, _, start, end = found
        raw = text[at + start : at + end]
        if ":" in raw or (dt.hour, dt.minute) != (0, 0):
            return raw
        clock = re.match(r"\s*,?\s*(\d{1,2}:\d{2})", text[at + end :])
        if clock:
            return f"{raw} {clock.group(1)}"
        date_only = date_only or raw
        at += end
    return date_only


def quoted_numbers(text: str) -> list[tuple[float, int]]:
    """Numbers of three or more digits that a person wrote down, as (value, decimals). Years are left out."""
    out = []
    for raw in _NUMBER.findall(text):
        digits = raw.replace(" ", "")
        cut = max(digits.rfind("."), digits.rfind(","))
        tail = digits[cut + 1 :] if cut >= 0 else ""
        same_twice = cut >= 0 and digits.count(digits[cut]) > 1
        decimals = len(tail) if cut >= 0 and len(tail) != 3 and not same_twice else 0
        whole = re.sub(r"\D", "", digits[:cut] if decimals else digits)
        value = float(f"{whole}.{tail}") if decimals else float(whole)
        if not decimals and 1990 <= value <= 2100 and len(raw) == 4:
            continue
        out.append((value, decimals))
    return list(dict.fromkeys(out))


def plain(text: str) -> str:
    """Accents removed, so that diárias and diarias are one word."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


_VEVENT = re.compile(r"BEGIN:VEVENT\r?\n(.*?)END:VEVENT", re.S)


def calendar_entries(text: str) -> list[tuple[int, int, str, datetime, datetime]]:
    """Entries of an iCalendar file as (first line, last line, title, start, end). A day entry covers the whole day."""
    out = []
    for m in _VEVENT.finditer(text):
        fields = dict(
            (key.split(";", 1)[0], value.strip())
            for key, _, value in (ln.partition(":") for ln in m.group(1).splitlines())
            if value
        )
        start, end = _ical(fields.get("DTSTART")), _ical(fields.get("DTEND"))
        if start is None:
            continue
        first = text.count("\n", 0, m.start()) + 1
        last = text.count("\n", 0, m.end()) + 1
        out.append((first, last, fields.get("SUMMARY", ""), start, end or start + timedelta(days=1)))
    return out


def _ical(value: str | None) -> datetime | None:
    m = re.fullmatch(r"(\d{8})(?:T(\d{6})Z?)?", value or "")
    try:
        return datetime.strptime(m.group(1) + (m.group(2) or "000000"), "%Y%m%d%H%M%S") if m else None
    except ValueError:
        return None
