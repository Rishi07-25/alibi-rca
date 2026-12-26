"""One dashboard run: the agent works in a thread while the page reads its trace, then its package."""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from alibi.agent import Options, Run
from alibi.gateway import SourceAdapter
from alibi.report.build import write_outputs
from alibi.review import record, reinvestigate
from alibi.timeutil import iso

CHART_SPAN = timedelta(hours=60)


@dataclass(frozen=True)
class SentBack:
    """A person returned an earlier package with a question. This run answers it."""

    out_dir: Path
    by: str
    question: str


@dataclass
class Session:
    id: str
    bundle: Path | SourceAdapter
    out_dir: Path
    opts: Options
    description: str | None = None
    sent_back: SentBack | None = None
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
                    assert isinstance(self.bundle, Path)
                    self._investigate(_described_copy(self.bundle, self.description, Path(tmp)))
            self.state = "done"
        except Exception as exc:  # the page must show a failure, not wait for ever
            self.error = f"{type(exc).__name__}: {exc}"
            self.state = "failed"

    def _investigate(self, bundle: Path | SourceAdapter) -> None:
        if self.sent_back:
            back = self.sent_back
            self.run, self.out_dir = reinvestigate(back.out_dir, bundle, self.opts, back.by, back.question)
        else:
            self.run = Run(bundle, self.opts)
        self.run.execute()
        write_outputs(self.run, self.out_dir)
        self.package = json.loads((self.out_dir / "package.json").read_text(encoding="utf-8"))
        self.path = _path(self.run)

    def has(self, name: str) -> bool:
        return self.state == "done" and (self.out_dir / name).is_file()

    def steps(self, after: int) -> list[dict[str, Any]]:
        return list(self.run.trace.steps[after:]) if self.run else []

    def history(self) -> dict[str, Any] | None:
        return _history(self.run) if self.run else None

    def record_review(self, decision: str, reviewer: str, note: str) -> dict[str, Any]:
        """A person's decision, kept in its own file. The agent's package is never edited and nothing is applied."""
        if self.state != "done":
            raise ValueError("the investigation has not finished")
        with self.lock:
            self.review = record(self.out_dir, decision, reviewer, note)
        return self.review


def _described_copy(bundle: Path, description: str, tmp: Path) -> Path:
    """The same evidence with the typed description as its only signal. The original bundle is not touched."""
    copy = tmp / bundle.name

    def skip(folder: str, names: list[str]) -> list[str]:
        return [n for n in names if Path(folder) == bundle and Path(n).stem.lower() in ("signal", "trigger")]

    shutil.copytree(bundle, copy, symlinks=True, ignore=skip)
    (copy / "signal.txt").write_text(f"{description}\n", encoding="utf-8")
    return copy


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
