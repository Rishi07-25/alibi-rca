"""Rehearse a proposed fix in the offline sandbox before a person sees it.

broken  = the pipeline as it runs now          healthy = the pipeline before any of the changes
fixed   = broken with only the proposed fix    recovery = (fixed - broken) / (healthy - broken)

Every table the pipeline builds is compared row by row, so a fix that repairs the metric but damages rows that were
right before is caught. The bundle and the real systems are never touched.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace

import duckdb

from alibi.config import AlibiConfig
from alibi.remediate.adapt import Adapter
from alibi.replay.runner import ReplayKit
from alibi.replay.sandbox import ReplayState, SandboxError, Snapshot, run_snapshot


@dataclass(frozen=True)
class TableEffect:
    table: str
    rows: int
    rows_changed: int
    rows_still_wrong: int
    rows_made_worse: int


@dataclass
class Rehearsal:
    status: str  # passed | side_effects | insufficient | failed | not_possible
    reason: str
    before: float | None = None
    after: float | None = None
    healthy: float | None = None
    recovery: float | None = None
    clears_alert: bool | None = None
    tables: list[TableEffect] = field(default_factory=list)
    not_compared: list[str] = field(default_factory=list)
    runs: int = 0

    @property
    def rows_made_worse(self) -> int:
        return sum(t.rows_made_worse for t in self.tables)


@dataclass
class Stage:
    """Holds the broken and healthy runs, so each candidate fix costs one more sandbox run."""

    kit: ReplayKit
    cfg: AlibiConfig
    threshold: float | None  # the alert's own threshold
    drop: bool  # True when lower is worse
    deadline: float | None = None
    broken: Snapshot | None = None
    healthy: Snapshot | None = None
    runs: int = 0
    seen: dict[tuple, Rehearsal] = field(default_factory=dict)

    def rehearse(self, undo: list[str], adapters: list[Adapter]) -> Rehearsal:
        """Run the pipeline with every suspect in ``undo`` put back and every adapter added in front of it."""
        everything = set(range(len(self.kit.artifacts)))
        undone = set()
        for sid in undo:
            own = self.kit.artifacts_for(sid)
            if not own:
                return Rehearsal("not_possible", f"the replay material does not cover {sid}")
            undone |= own
        key = (frozenset(undone), tuple(a.sql for a in adapters))
        if key not in self.seen:
            self.seen[key] = self._try(everything, undone, adapters)
        return self.seen[key]

    def _try(self, everything: set[int], undone: set[int], adapters: list[Adapter]) -> Rehearsal:
        used = self.runs
        try:
            if self.broken is None:
                self.broken = self._run(self.kit.state(everything))
                self.healthy = self._run(self.kit.state(set()))
            state = self.kit.state(everything - undone)
            for adapter in adapters:
                state = with_adapter(state, adapter)
            fixed = self._run(state)
        except (SandboxError, duckdb.Error) as exc:
            return Rehearsal("failed", f"the pipeline did not run with this fix: {exc}", runs=self.runs - used)
        return self._judge(fixed, self.runs - used)

    def _run(self, state: ReplayState) -> Snapshot:
        self.runs += 1
        return run_snapshot(state, self.kit.metric_sql, self.cfg.replay, self.deadline)

    def _judge(self, fixed: Snapshot, runs: int) -> Rehearsal:
        assert self.broken and self.healthy
        gap = self.healthy.value - self.broken.value
        recovery = (fixed.value - self.broken.value) / gap if abs(gap) > 1e-9 else 0.0
        clears = None
        if self.threshold is not None:
            clears = fixed.value >= self.threshold if self.drop else fixed.value <= self.threshold
        skipped = sorted({*fixed.skipped, *self.broken.skipped, *self.healthy.skipped})
        names = [t for t in self.broken.tables if t in self.healthy.tables and t not in skipped]
        # A table that the fix makes disappear has lost all its rows, so it is compared as an empty one.
        effects = [_effect(t, self.broken.tables[t], self.healthy.tables[t], fixed.tables.get(t, Counter())) for t in names]
        r = Rehearsal(
            "passed",
            "",
            before=self.broken.value,
            after=fixed.value,
            healthy=self.healthy.value,
            recovery=round(recovery, 4) + 0.0,
            clears_alert=clears,
            tables=effects,
            not_compared=skipped,
            runs=runs,
        )
        if self.kit.same_error:
            r.before = r.after = r.healthy = None  # there is no metric here, only whether the pipeline runs
            runs_now = fixed.value > 0
            r.status = "passed" if runs_now else "insufficient"
            r.reason = "the pipeline runs to its end again" if runs_now else "the pipeline still stops with the same error"
            if runs_now and r.rows_made_worse:
                r.status = "side_effects"
                r.reason += f", but {r.rows_made_worse} rows that were right are now wrong"
            return r
        need = self.cfg.confidence.replay_threshold
        moved = (
            f"the metric goes from {r.before:.4g} to {r.after:.4g} (healthy {r.healthy:.4g}), {recovery:.0%} of the damage undone"
        )
        if recovery < need:
            r.status, r.reason = "insufficient", f"{moved}; {need:.0%} is needed"
        elif r.rows_made_worse:
            r.status, r.reason = "side_effects", f"{moved}, but {r.rows_made_worse} rows that were right are now wrong"
        elif skipped:
            r.reason = f"{moved}; no compared row that was right became wrong, and {len(skipped)} large tables were not compared"
        else:
            r.reason = f"{moved}; no row that was right became wrong"
        return r


def _effect(name: str, broken: Counter, healthy: Counter, fixed: Counter) -> TableEffect:
    right_before = broken & healthy
    return TableEffect(
        name,
        rows=fixed.total(),
        rows_changed=max((broken - fixed).total(), (fixed - broken).total()),
        rows_still_wrong=(healthy - fixed).total(),
        rows_made_worse=(right_before - fixed).total(),
    )


def with_adapter(state: ReplayState, adapter: Adapter) -> ReplayState:
    name = adapter_file(adapter)
    if name in state.sql:
        raise SandboxError(f"the pipeline already has a step called {name}")
    return replace(state, sql={name: adapter.sql, **state.sql}, pipeline=(name, *state.pipeline))


def adapter_file(adapter: Adapter) -> str:
    return f"sql/normalise_{adapter.table}.sql"
