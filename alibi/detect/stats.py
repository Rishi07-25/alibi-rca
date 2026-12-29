"""Robust baselines for metric series: median and MAD over the same hour of day (and same weekday)."""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta

from alibi.bundle.records import MetricPoint
from alibi.config import DetectConfig
from alibi.investigate.lineage import norm


@dataclass(frozen=True)
class SeriesKey:
    metric: str
    component: str | None
    segment: str | None

    def label(self) -> str:
        parts = [self.metric]
        if self.component:
            parts.append(f"@{self.component}")
        if self.segment:
            parts.append(f"[{self.segment}]")
        return "".join(parts)


@dataclass(frozen=True)
class Baseline:
    method: str
    n: int
    median: float
    scale: float
    sample_ids: tuple[str, ...]

    def z(self, value: float) -> float:
        return (value - self.median) / self.scale


@dataclass(frozen=True)
class Finding:
    key: SeriesKey
    anomalous: bool
    onset: datetime | None
    peak_z: float
    last_z: float | None
    last_value: float | None
    baseline_median: float | None
    n_points: int  # points that had a baseline to be compared with
    evidence_ids: tuple[str, ...]

    @property
    def no_data(self) -> bool:
        """Nothing could be compared, so ``anomalous`` being False does not mean healthy."""
        return self.n_points == 0


def _robust(values: list[float]) -> tuple[float, float]:
    med = statistics.median(values)
    mad = statistics.median(abs(v - med) for v in values)
    return med, mad


ONSET_SHARE = 0.1
SHORT_SERIES = 24  # points
SHORT_METHOD = "first half of a short series"
SPARSE = timedelta(hours=5)
EXPORT_LAG = timedelta(hours=6)


def _climbs(sizes: list[float]) -> bool:
    """A figure that grows step by step, such as a disk that fills up, began with its first small step."""
    return len(sizes) >= 5 and all(b > a for a, b in zip(sizes, sizes[1:], strict=False))


def _scale(med: float, mad: float) -> float:
    return max(1.4826 * mad, 1e-6 + 0.005 * abs(med))


def is_anomalous(z: float, direction: str | None, threshold: float) -> bool:
    if direction == "drop":
        return z <= -threshold
    if direction == "rise":
        return z >= threshold
    return abs(z) >= threshold


class MetricIndex:
    def __init__(self, points: list[MetricPoint], cfg: DetectConfig) -> None:
        self.cfg = cfg
        self._series: dict[SeriesKey, list[MetricPoint]] = {}
        self.add(points)

    def add(self, points: list[MetricPoint]) -> None:
        for p in points:
            self._series.setdefault(SeriesKey(p.metric, p.component, p.segment), []).append(p)
        self._cadence: dict[SeriesKey, timedelta] = {}
        self._by_slot: dict[SeriesKey, dict[tuple[int, int], list[MetricPoint]]] = {}
        for key, pts in self._series.items():
            pts.sort(key=lambda x: x.ts)
            slots: dict[tuple[int, int], list[MetricPoint]] = {}
            for p in pts:
                slots.setdefault((p.ts.hour, p.ts.minute), []).append(p)
            self._by_slot[key] = slots

    def series_keys(self) -> list[SeriesKey]:
        return sorted(self._series, key=lambda k: (k.metric, k.component or "", k.segment or ""))

    def series(self, key: SeriesKey) -> list[MetricPoint]:
        return self._series.get(key, [])

    def find(self, metric: str | None = None, component: str | None = None, segment: str | None = None) -> list[SeriesKey]:
        out = []
        for k in self.series_keys():
            if metric and norm(k.metric) != norm(metric):
                continue
            if component and k.component and norm(k.component) != norm(component):
                continue
            if segment and k.segment and norm(k.segment) != norm(segment):
                continue
            out.append(k)
        return out

    def baseline(self, key: SeriesKey, ts: datetime, weekday: bool = False) -> Baseline | None:
        slot = self._by_slot.get(key, {}).get((ts.hour, ts.minute))
        if self.cadence(key) >= timedelta(hours=20):  # one figure a day: the clock change must not split the history
            slot = self._series[key]
        if not slot:
            slot = self._nearest_slot(key, ts)
        lo = ts - timedelta(days=self.cfg.history_days)
        hist = [p for p in slot if lo <= p.ts < ts - timedelta(hours=20)]
        if weekday:
            hist = [p for p in hist if p.ts.weekday() == ts.weekday()]
        need = self.cfg.min_weekday_samples if weekday else self.cfg.min_samples
        if len(hist) < need:
            return None if weekday else self._start_of_short_series(key, ts)
        med, mad = _robust([p.value for p in hist])
        scale = _scale(med, mad)
        if weekday:
            hour_bl = self.baseline(key, ts, weekday=False)
            if hour_bl:
                scale = max(scale, 0.5 * hour_bl.scale)
        method = "same weekday and hour" if weekday else "same hour of day"
        return Baseline(method, len(hist), med, scale, tuple(p.evidence_id for p in hist[-3:]))

    def _start_of_short_series(self, key: SeriesKey, ts: datetime) -> Baseline | None:
        """An export of a few hours has no earlier day to compare with. Its first half then shows what was usual.

        The whole range of that half counts as usual, because nobody can tell a daily rhythm from a fault in so few hours.
        """
        points = self._series.get(key, [])
        if len(points) < SHORT_SERIES or points[-1].ts - points[0].ts > timedelta(days=self.cfg.min_samples):
            return None
        start = points[: len(points) // 2]
        if ts < start[-1].ts:
            return None
        values = [p.value for p in start]
        med, mad = _robust(values)
        scale = max(_scale(med, mad), (max(values) - min(values)) / 3)
        return Baseline(SHORT_METHOD, len(start), med, scale, tuple(p.evidence_id for p in start[-3:]))

    def _nearest_slot(self, key: SeriesKey, ts: datetime) -> list[MetricPoint]:
        """For series that are not hourly-aligned, use every point within 30 minutes of the same time of day."""
        target = ts.hour * 60 + ts.minute
        return [p for p in self._series.get(key, []) if abs((p.ts.hour * 60 + p.ts.minute) - target) <= 30]

    def point_at(self, key: SeriesKey, ts: datetime, tolerance_minutes: int = 45) -> MetricPoint | None:
        best = None
        for p in self._series.get(key, []):
            d = abs((p.ts - ts).total_seconds()) / 60
            if d <= tolerance_minutes and (best is None or d < abs((best.ts - ts).total_seconds()) / 60):
                best = p
        return best

    def cadence(self, key: SeriesKey) -> timedelta:
        """The usual time between two points of a series."""
        if key not in self._cadence:
            times = sorted({p.ts for p in self._series.get(key, [])})[-60:]
            gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
            self._cadence[key] = statistics.median(gaps) if gaps else timedelta(0)
        return self._cadence[key]

    def is_sparse(self, key: SeriesKey) -> bool:
        """Figures per day or per shift. A row then stands for the time until the next one, not for a moment."""
        return self.cadence(key) >= SPARSE

    def latest(self, key: SeriesKey, ts: datetime) -> MetricPoint | None:
        """The value that was current at a time. For a daily figure that is the last row, even if it is a day old."""
        near = self.point_at(key, ts)
        if near is not None:
            return near
        # An hourly export is often taken a while before the report about it is finished.
        # A row for a day is about the whole day, and reports are often written after a weekend.
        reach = 3.5 * self.cadence(key) if self.is_sparse(key) else EXPORT_LAG
        past = [p for p in self._series[key] if p.ts <= ts and ts - p.ts <= reach]
        return past[-1] if past else None

    def _usual_for_weekday(self, key: SeriesKey, p: MetricPoint, direction: str | None) -> bool:
        """True for a value that is odd for the hour but usual for this day of the week, such as a quiet Sunday.
        Without this, a normal dip just before a fault looks like the start of it."""
        bl = self.baseline(key, p.ts, weekday=True)
        return bl is not None and not is_anomalous(bl.z(p.value), direction, self.cfg.robust_z_threshold)

    def analyse(self, key: SeriesKey, start: datetime, end: datetime, direction: str | None) -> Finding:
        """Is the series anomalous between start and end? Onset = first anomalous point of the final run."""
        pts = [p for p in self._series.get(key, []) if start <= p.ts <= end]
        zs: list[tuple[MetricPoint, float]] = []
        size: dict[str, float] = {}  # distance from the usual value, by evidence ID
        for p in pts:
            bl = self.baseline(key, p.ts)
            if bl is not None:
                zs.append((p, bl.z(p.value)))
                size[p.evidence_id] = abs(p.value - bl.median)
        thr = self.cfg.robust_z_threshold
        onset = None
        run: list[MetricPoint] = []
        for p, z in zs:
            if is_anomalous(z, direction, thr) and not self._usual_for_weekday(key, p, direction):
                run.append(p)
            else:
                run = []
        if run:
            biggest = max(size[p.evidence_id] for p in run)
            small = [p for p in run if size[p.evidence_id] < ONSET_SHARE * biggest]
            steady = _climbs([size[p.evidence_id] for p in run[: len(small) + 1]]) if small == run[: len(small)] else False
            while (
                not steady and size[run[0].evidence_id] < ONSET_SHARE * biggest
            ):  # a wobble just before the break is not its start
                run.pop(0)
            onset = run[0].ts
        peak = max((abs(z) for _, z in zs), default=0.0)
        last_z = zs[-1][1] if zs else None
        final_bl = self.baseline(key, end)
        ids = tuple(p.evidence_id for p in run[:2] + run[-1:]) if run else tuple(p.evidence_id for p, _ in zs[-1:])
        return Finding(
            key=key,
            anomalous=bool(run) and run[-1] is zs[-1][0],
            onset=onset,
            peak_z=round(peak, 2),
            last_z=round(last_z, 2) if last_z is not None else None,
            last_value=zs[-1][0].value if zs else None,
            baseline_median=final_bl.median if final_bl else None,
            n_points=len(zs),
            evidence_ids=tuple(dict.fromkeys(ids)),
        )
