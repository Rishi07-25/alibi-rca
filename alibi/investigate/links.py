"""What ties a change to a failure when nobody exported the lineage.

Three weaker links that code can still check: a shared name, a figure that moved right after the change, and SQL that can
do what the figure did. None of them is a test, so the confidence rules stop at SUSPECTED for them.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from alibi.bundle.records import Bundle, Change
from alibi.detect.detector import Detection
from alibi.detect.stats import MetricIndex, SeriesKey
from alibi.investigate.lineage import norm

MIN_SINGLE = 8  # a single shared word has to be this long to count as a name
_ADDED = re.compile(r"^\+(?!\+\+)(.*)$", re.M)
_REMOVED = re.compile(r"^-(?!--)(.*)$", re.M)
_FEWER = re.compile(
    r"(?i)\b(?:where|and|having|on|qualify)\b.*(?:=|<|>|\bin\b|\bis\b|\blike\b|\bbetween\b)|\binner join\b|\blimit \d|\bdistinct\b"
)
_MORE = re.compile(r"(?i)\b(?:left|right|full|cross|outer)?\s*join\b|\bunion all\b|\bunnest\b|\bflatten\b")


def shared_name(names: list[str], targets: list[str]) -> tuple[str, str] | None:
    """The first pair that is the same thing under two names: raw.orders and landing.orders, or orders and orders_by_hub."""
    for a in names:
        for b in targets:
            if same_thing(a, b):
                return a, b
    return None


def same_thing(a: str, b: str) -> bool:
    x, y = norm(a), norm(b)
    if not x or not y:
        return False
    tail_x, tail_y = (norm(re.split(r"[./:]", n.strip("./:"))[-1]) for n in (a, b))
    if x == y or (tail_x == tail_y and len(tail_x) >= 5):
        return True
    short, long = sorted((tail_x, tail_y), key=len)
    if f"_{short}_" not in f"_{long}_":
        return False
    return "_" in short or len(short) >= MIN_SINGLE


def change_names(component: str | None, change: Change | None) -> list[str]:
    names = [component or ""]
    for f in change.files if change else []:
        names.append(f.rsplit("/", 1)[-1].split(".", 1)[0])
    return [n for n in dict.fromkeys(names) if n]


def symptom_names(bundle: Bundle, det: Detection) -> list[str]:
    sig = bundle.signal
    names = [sig.component if sig else None, det.series.component if det.series else None]
    return [n for n in dict.fromkeys(names) if n]


def moved_after(bundle: Bundle, index: MetricIndex, names: list[str], text: str, at: datetime, observed: datetime):
    """The figure of a named job's runs that left its usual range at the first run after ``at``: (label, onset, ids)."""
    figures = {(p.metric, p.component) for p in bundle.run_numbers}
    spoken = f"_{norm(text)}_"
    for key in index.series_keys():
        if (key.metric, key.component) not in figures:
            continue
        job = key.component or ""
        if not (shared_name(names, [job]) or any(len(w) >= MIN_SINGLE and f"_{w}_" in spoken for w in _heads(job))):
            continue
        hit = _first_move(index, key, at, observed)
        if hit:
            return hit
    return None


def main_part(index: MetricIndex, key: SeriesKey, at: datetime) -> tuple[str, float, str] | None:
    """The part of a total that accounts for most of its move: (name, share, evidence ID)."""
    parts = [k for k in index.find(key.metric, key.component) if k.segment]
    if key.segment is not None or len(parts) < 2:
        return None
    point = index.latest(key, at)
    usual = index.baseline(key, point.ts) if point else None
    if point is None or usual is None or point.value == usual.median:
        return None
    best = None
    for part in parts:
        now = next((p for p in index.series(part) if p.ts == point.ts), None)
        before = index.baseline(part, point.ts)
        moved = (now.value if now else 0.0) - (before.median if before else 0.0)
        share = moved / (point.value - usual.median)
        if best is None or share > best[1]:
            best = (part.segment or "", share, now.evidence_id if now else point.evidence_id)
    return best if best and best[1] >= 0.5 else None


def names_part(text: str, segment: str) -> str | None:
    """A change that names the very site, service or feed that is off."""
    for piece in segment.split(" / "):
        if len(piece) >= 4 and any(c.isalpha() for c in piece) and re.search(rf"(?i)(?<!\w){re.escape(piece)}(?!\w)", text):
            return piece
    return None


def _heads(job: str) -> list[str]:
    """fechamento-diario is also just called fechamento."""
    parts = norm(job).split("_")
    return ["_".join(parts[:n]) for n in range(len(parts), 0, -1)]


def _first_move(index: MetricIndex, key: SeriesKey, at: datetime, observed: datetime):
    points = [p for p in index.series(key) if p.ts <= observed]
    before, after = [p for p in points if p.ts <= at], [p for p in points if p.ts > at]
    if len(before) < index.cfg.min_samples or not after:
        return None
    found = index.analyse(key, at - 7 * max(index.cadence(key), timedelta(hours=1)), observed, None)
    if found.anomalous and found.onset == after[0].ts:
        return key.label(), found.onset, list(found.evidence_ids), before[-1], after[0]
    return None


def sql_effect(diff: str, direction: str | None) -> str | None:
    """Does the SQL that was added or removed do what the figure did: lose rows, or multiply them?"""
    if direction is None or not re.search(r"(?m)^\+\+\+ .*\.sql", diff):
        return None
    added = [ln.strip() for ln in _ADDED.findall(diff) if not ln.strip().startswith("--")]
    removed = [ln.strip() for ln in _REMOVED.findall(diff) if not ln.strip().startswith("--")]
    rules = ((_FEWER, added, "adds"), (_MORE, removed, "removes"))
    if direction == "rise":
        rules = ((_MORE, added, "adds"), (_FEWER, removed, "removes"))
    for rx, lines, verb in rules:
        other = removed if lines is added else added
        for ln in lines:
            if rx.search(ln) and not any(_like(ln, o) for o in other):
                return f"the change {verb} '{ln[:120]}', which can make the figure {'fall' if direction == 'drop' else 'rise'}"
    return None


_SCHEDULE = re.compile(r"(?i)time_?zone|\btz\b|\bcron|schedule|daylight|\butc\b|\b[A-Z][a-z]+/[A-Z][a-z]+\b")


def clock_effect(text: str, moved_hours: float | None) -> str | None:
    """A daily time that jumped by a whole hour or more fits a change of time zone or schedule."""
    if moved_hours is None or not _SCHEDULE.search(text):
        return None
    whole = round(moved_hours)
    if whole == 0 or abs(whole) > 14 or abs(moved_hours - whole) > 0.25:
        return None
    return f"the change touches a schedule or time zone, and the time moved by {moved_hours:+.1f} h"


def _like(a: str, b: str) -> bool:
    """The same line with one name replaced is a rename, not a new condition."""
    wa, wb = re.findall(r"\w+", a.lower()), re.findall(r"\w+", b.lower())
    return len(wa) == len(wb) and sum(x != y for x, y in zip(wa, wb, strict=True)) <= 2
