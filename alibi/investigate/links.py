"""What ties a change to a failure when nobody exported the lineage.

Three weaker links that code can still check: a shared name, a figure that moved right after the change, and SQL that can
do what the figure did. None of them is a test, so the confidence rules stop at SUSPECTED for them.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from alibi.bundle.prose import quoted_numbers
from alibi.bundle.records import Bundle, Change, LogLine
from alibi.config import DetectConfig
from alibi.detect.detector import Detection
from alibi.detect.stats import MetricIndex, SeriesKey
from alibi.investigate.lineage import norm
from alibi.timeutil import iso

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


def moved_after(bundle: Bundle, cfg: DetectConfig, names: list[str], text: str, at: datetime, observed: datetime):
    """The figure of a named job's runs that left its usual range at the first run after ``at``: (label, onset, ids)."""
    if not bundle.run_numbers:
        return None
    if bundle.run_index is None:
        bundle.run_index = MetricIndex(bundle.run_numbers, cfg)
    index: MetricIndex = bundle.run_index
    spoken = f"_{norm(text)}_"
    for key in index.series_keys():
        job = key.component or ""
        if not (shared_name(names, [job]) or any(len(w) >= MIN_SINGLE and f"_{w}_" in spoken for w in _heads(job))):
            continue
        hit = _first_move(index, key, at, observed)
        if hit:
            return hit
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


def _like(a: str, b: str) -> bool:
    """The same line with one name replaced is a rename, not a new condition."""
    wa, wb = re.findall(r"\w+", a.lower()), re.findall(r"\w+", b.lower())
    return len(wa) == len(wb) and sum(x != y for x, y in zip(wa, wb, strict=True)) <= 2


def quoted_lines(bundle: Bundle) -> list[LogLine]:
    """Log lines that hold a figure which the report itself names, to the last digit."""
    sig = bundle.signal
    if sig is None or not sig.message:
        return []
    wanted = {v for v, _ in quoted_numbers(sig.message) if v >= 10_000}
    if not wanted:
        return []
    out = []
    for ln in bundle.logs:
        if any(v in wanted for v in _numbers(ln.message)):
            out.append(ln)
    return out if len(out) <= 5 else []


def _numbers(text: str) -> set[float]:
    return {float(n) for n in re.findall(r"(?<![\w.])\d{5,15}(?:\.\d+)?(?![\w.])", text)}


def say_time(at: datetime | None) -> str:
    return iso(at) or "an unknown time"
