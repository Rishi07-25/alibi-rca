"""One dashboard run: the agent works in a thread while the page reads its trace, then its package."""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from alibi.agent import Options, Run
from alibi.report.build import write_outputs
from alibi.timeutil import iso

CHART_SPAN = timedelta(hours=60)
DECISIONS = ("approve", "reject", "request_more_investigation")


@dataclass
class Session:
    id: str
    bundle: Path
    out_dir: Path
    opts: Options
    description: str | None = None
    state: str = "running"  # running | done | failed
    error: str | None = None
    package: dict[str, Any] | None = None
    path: list[str] = field(default_factory=list)  # lineage nodes from the root cause to the symptom
    review: dict[str, Any] | None = None
    run: Run | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def start(self, on_finish: Callable[[], None]) -> None:
        def work() -> None:
            try:
                self._execute()
            finally:
                on_finish()

        threading.Thread(target=work, name=f"alibi-{self.id}", daemon=True).start()

    def _execute(self) -> None:
        try:
            if self.description is None:
                self._investigate(self.bundle)
            else:
                with tempfile.TemporaryDirectory(prefix="alibi-ui-") as tmp:
                    self._investigate(self._described_copy(Path(tmp)))
            self.state = "done"
        except Exception as exc:  # the page must show a failure, not wait for ever
            self.error = f"{type(exc).__name__}: {exc}"
            self.state = "failed"

    def _investigate(self, bundle: Path) -> None:
        self.run = Run(bundle, self.opts)
        self.run.execute()
        write_outputs(self.run, self.out_dir)
        self.package = json.loads((self.out_dir / "package.json").read_text(encoding="utf-8"))
        self.path = _path(self.run)

    def _described_copy(self, tmp: Path) -> Path:
        """The same evidence with the typed description as its only signal. The original bundle is not touched."""
        copy = tmp / self.bundle.name

        def skip(folder: str, names: list[str]) -> list[str]:
            return [n for n in names if Path(folder) == self.bundle and Path(n).stem.lower() in ("signal", "trigger")]

        shutil.copytree(self.bundle, copy, symlinks=True, ignore=skip)
        (copy / "signal.txt").write_text(f"{self.description}\n", encoding="utf-8")
        return copy

    def steps(self, after: int) -> list[dict[str, Any]]:
        return list(self.run.trace.steps[after:]) if self.run else []

    def history(self) -> dict[str, Any] | None:
        return _history(self.run) if self.run else None

    def record_review(self, decision: str, reviewer: str, note: str) -> dict[str, Any]:
        """A person's decision, kept in its own file. The agent's package is never edited and nothing is applied."""
        if self.state != "done":
            raise ValueError("the investigation has not finished")
        if decision not in DECISIONS:
            raise ValueError(f"decision must be one of {', '.join(DECISIONS)}")
        if not reviewer.strip():
            raise ValueError("enter the reviewer's name")
        with self.lock:
            self.review = {
                "decision": decision,
                "decided_by": reviewer.strip()[:80],
                "note": note.strip()[:1000],
                "decided_at": iso(datetime.now(UTC)),
                "applied": False,
            }
            (self.out_dir / "review.json").write_text(json.dumps(self.review, indent=2) + "\n", encoding="utf-8")
        return self.review


def _history(run: Run) -> dict[str, Any] | None:
    """The signal's own values next to what is normal for each hour, for the chart."""
    det, index = run.det, run.index
    if det is None or index is None or det.series is None:
        return None
    signal = run.bundle.signal if run.bundle else None
    points = index.series(det.series)
    if not points:
        return None
    end = signal.observed_at if signal and signal.observed_at else points[-1].ts
    rows = []
    for p in points:
        if end - CHART_SPAN <= p.ts <= end:
            normal = index.baseline(det.series, p.ts)
            rows.append({"t": iso(p.ts), "value": p.value, "normal": normal.median if normal else None})
    return {"label": det.series.label(), "threshold": signal.threshold if signal else None, "points": rows}


def _path(run: Run) -> list[str]:
    if run.leader is None or run.det is None or run.confidence.level == "UNKNOWN":
        return []
    start, end = run.graph.resolve(run.leader.component), run.graph.resolve(run.det.signal_node)
    if start is None or end is None:
        return []
    return [run.graph.display(n) or n for n in run.graph.path(start, end)]
