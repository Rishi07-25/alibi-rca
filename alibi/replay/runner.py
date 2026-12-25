"""Stage 3: undo and inject each replayable suspect in the sandbox. Code only, no LLM.

broken  = every change at its ``after`` version (what production is running)
healthy = every change at its ``before`` version
undo(S)   = broken with S at ``before``.   recovery   = (undo - broken) / (healthy - broken)
inject(S) = healthy with S at ``after``.   recreation = (inject - healthy) / (broken - healthy)
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from pathlib import PurePosixPath

import yaml

from alibi.config import AlibiConfig
from alibi.gateway import AccessDenied, ReadOnlyGateway
from alibi.investigate.lineage import Lineage, norm
from alibi.investigate.suspects import Suspect
from alibi.replay.sandbox import OutOfTime, ReplayState, SandboxError, run_metric

HARD_CHECKS = ("timing", "lineage", "control")
ACTIONS = {"revert_sql": "sql", "revert_config": "config", "restore_schema": None, "replace_partition": "table"}


@dataclass
class Artifact:
    action: str
    kind: str  # sql | config | table
    target: str
    before: str
    after: str
    suspect_id: str | None
    ref: str


@dataclass
class SuspectReplay:
    suspect_id: str
    action: str
    target: str
    undo_value: float
    inject_value: float
    undo_recovery: float
    inject_recreation: float
    passes: bool


@dataclass
class ReplayKit:
    """Everything needed to build another version of the pipeline from the same material (used by fix rehearsals)."""

    gw: ReadOnlyGateway
    base: str
    manifest: dict
    artifacts: list[Artifact]
    metric_sql: str

    def state(self, use_after: set[int]) -> ReplayState:
        return _state(self.gw, self.base, self.manifest, self.artifacts, use_after)

    def artifact_for(self, suspect_id: str) -> int | None:
        return next((i for i, a in enumerate(self.artifacts) if a.suspect_id == suspect_id), None)


@dataclass
class ReplayResult:
    status: str  # not_available | not_run | skipped | failed | unfaithful | complete | partial
    detail: str
    broken_value: float | None = None
    healthy_value: float | None = None
    observed_value: float | None = None
    faithful: bool = False
    per_suspect: list[SuspectReplay] = field(default_factory=list)
    pairs: list[dict[str, object]] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)
    not_replayable: list[str] = field(default_factory=list)
    runs: int = 0
    evidence_id: str | None = None
    kit: ReplayKit | None = None


def run_replay(
    gw: ReadOnlyGateway,
    replay_files: list[str],
    suspects: list[Suspect],
    graph: Lineage,
    observed: float | None,
    cfg: AlibiConfig,
    deadline: float | None = None,
) -> ReplayResult:
    try:
        return _run_replay(gw, replay_files, suspects, graph, observed, cfg, deadline)
    except OutOfTime as exc:
        return ReplayResult("failed", f"replay stopped: {exc}")


def _run_replay(
    gw: ReadOnlyGateway,
    replay_files: list[str],
    suspects: list[Suspect],
    graph: Lineage,
    observed: float | None,
    cfg: AlibiConfig,
    deadline: float | None,
) -> ReplayResult:
    manifest_path = next(
        (f for f in replay_files if PurePosixPath(f).name in ("manifest.yaml", "manifest.yml", "manifest.json")), None
    )
    if manifest_path is None:
        return ReplayResult("not_available", "no replay manifest in the bundle")
    base = str(PurePosixPath(manifest_path).parent)
    try:
        manifest = yaml.safe_load(gw.read_text(manifest_path)) or {}
        arts, unmatched = _artifacts(gw, base, manifest, suspects, graph)
        broken = _state(gw, base, manifest, arts, use_after=set(range(len(arts))))
        healthy = _state(gw, base, manifest, arts, use_after=set())
        metric_sql = (
            _read(gw, base, str(manifest["metric_query"]))
            if str(manifest["metric_query"]).endswith(".sql")
            else str(manifest["metric_query"])
        )
    except (KeyError, TypeError, ValueError, yaml.YAMLError, AccessDenied, FileNotFoundError, SandboxError) as exc:
        return ReplayResult("failed", f"replay material unusable: {type(exc).__name__}: {exc}")
    open_ids = {s.id for s in suspects if not any(s.checks.get(k) and s.checks[k].result == "against" for k in HARD_CHECKS)}
    if not any(a.suspect_id in open_ids for a in arts):
        return ReplayResult(
            "skipped",
            "replay cannot separate the remaining suspects: none of them has replay material",
            unmatched=unmatched,
            not_replayable=sorted(open_ids),
        )
    res = ReplayResult("complete", "", unmatched=unmatched, kit=ReplayKit(gw, base, manifest, arts, metric_sql))
    res.not_replayable = [s.id for s in suspects if s.id not in {a.suspect_id for a in arts}]
    try:
        res.broken_value = run_metric(broken, metric_sql, cfg.replay, deadline)
        res.healthy_value = run_metric(healthy, metric_sql, cfg.replay, deadline)
        res.runs = 2
    except SandboxError as exc:
        return ReplayResult("failed", f"pipeline did not run in the sandbox: {exc}", unmatched=unmatched)
    res.observed_value = observed
    symptom = res.healthy_value - res.broken_value
    if abs(symptom) < 1e-9:
        res.status, res.detail = (
            "unfaithful",
            "the broken and healthy replays give the same value; replay cannot reproduce the symptom",
        )
        return res
    tol = cfg.confidence.replay_fidelity_tolerance
    if observed is not None:
        gap = abs(res.broken_value - observed) / abs(symptom)
        res.faithful = gap <= tol
        if not res.faithful:
            res.status = "unfaithful"
            res.detail = (
                f"broken replay gives {res.broken_value:.4g} but production observed {observed:.4g} "
                f"({gap:.0%} of the symptom apart, tolerance {tol:.0%})"
            )
            return res
    else:
        res.faithful = True
    thr = cfg.confidence.replay_threshold
    matched = [i for i, a in enumerate(arts) if a.suspect_id]
    for i in matched:
        a = arts[i]
        try:
            undo = run_metric(
                _state(gw, base, manifest, arts, use_after=set(range(len(arts))) - {i}), metric_sql, cfg.replay, deadline
            )
            inject = run_metric(_state(gw, base, manifest, arts, use_after={i}), metric_sql, cfg.replay, deadline)
        except SandboxError as exc:
            res.status = "partial"
            res.detail += f"{a.suspect_id}: replay failed ({exc}). "
            continue
        except OutOfTime as exc:
            res.status = "partial"
            res.detail += f"stopped before all suspects were replayed: {exc}. "
            return res
        res.runs += 2
        rec = (undo - res.broken_value) / (res.healthy_value - res.broken_value)
        rcr = (inject - res.healthy_value) / (res.broken_value - res.healthy_value)
        res.per_suspect.append(
            SuspectReplay(
                a.suspect_id,
                a.action,
                a.target,
                undo,
                inject,
                round(rec, 4) + 0.0,
                round(rcr, 4) + 0.0,
                rec >= thr and rcr >= thr,
            )
        )
    if not any(r.passes for r in res.per_suspect):
        try:
            _pairs(gw, base, manifest, arts, matched, metric_sql, res, cfg, deadline)
        except OutOfTime as exc:
            res.status = "partial"
            res.detail += f"pair replay stopped: {exc}. "
    res.detail = res.detail or f"{len(res.per_suspect)} suspect(s) replayed, {res.runs} sandbox runs"
    return res


def _pairs(gw, base, manifest, arts, matched, metric_sql, res: ReplayResult, cfg: AlibiConfig, deadline: float | None) -> None:
    thr = cfg.confidence.replay_threshold
    contributing = [r for r in res.per_suspect if r.undo_recovery > 0.05 or r.inject_recreation > 0.05]
    idx = {arts[i].suspect_id: i for i in matched}
    for a, b in list(itertools.combinations(sorted(contributing, key=lambda r: -r.undo_recovery), 2))[: cfg.replay.max_pairs]:
        i, j = idx[a.suspect_id], idx[b.suspect_id]
        try:
            undo = run_metric(
                _state(gw, base, manifest, arts, use_after=set(range(len(arts))) - {i, j}), metric_sql, cfg.replay, deadline
            )
            inject = run_metric(_state(gw, base, manifest, arts, use_after={i, j}), metric_sql, cfg.replay, deadline)
        except SandboxError as exc:
            res.pairs.append({"suspects": [a.suspect_id, b.suspect_id], "error": str(exc)})
            continue
        res.runs += 2
        rec = (undo - res.broken_value) / (res.healthy_value - res.broken_value)
        rcr = (inject - res.healthy_value) / (res.broken_value - res.healthy_value)
        res.pairs.append(
            {
                "suspects": [a.suspect_id, b.suspect_id],
                "undo_recovery": round(rec, 4),
                "inject_recreation": round(rcr, 4),
                "passes": rec >= thr and rcr >= thr,
            }
        )


def _artifacts(
    gw: ReadOnlyGateway, base: str, manifest: dict, suspects: list[Suspect], graph: Lineage
) -> tuple[list[Artifact], list[str]]:
    arts: list[Artifact] = []
    unmatched: list[str] = []
    by_id = {s.id: s for s in suspects}
    for n, entry in enumerate(manifest.get("changes") or []):
        action = str(entry.get("action", ""))
        if action not in ACTIONS:
            raise ValueError(f"unknown replay action {action!r}")
        target = str(entry["target"])
        kind = ACTIONS[action] or _kind_for_target(manifest, target)
        if kind == "config":
            before, after = str(entry["before"]), str(entry["after"])
        else:
            before, after = _read(gw, base, str(entry["before"])), _read(gw, base, str(entry["after"]))
        ref = str(entry.get("change_id") or entry.get("match") or f"entry {n}")
        sid = _match(entry, by_id, suspects, graph)
        if sid is None:
            unmatched.append(ref)
        arts.append(Artifact(action, kind, target, before, after, sid, ref))
    return arts, unmatched


def _kind_for_target(manifest: dict, target: str) -> str:
    return "table" if target in (manifest.get("tables") or {}) else "sql"


def _match(entry: dict, by_id: dict[str, Suspect], suspects: list[Suspect], graph: Lineage) -> str | None:
    cid = entry.get("change_id")
    if cid is not None and str(cid) in by_id:
        return str(cid)
    m = entry.get("match")
    if isinstance(m, dict):
        node = graph.resolve(str(m.get("component", "")))
        kind = norm(str(m.get("kind", "")))
        for s in suspects:
            if s.node == node and (not kind or norm(s.kind) == kind):
                return s.id
    return None


def _state(gw: ReadOnlyGateway, base: str, manifest: dict, arts: list[Artifact], use_after: set[int]) -> ReplayState:
    pipeline = [str(x) for x in manifest["pipeline"]]
    sql = {p: _read(gw, base, p) for p in pipeline}
    tables = {str(k): _read(gw, base, str(v)) for k, v in (manifest.get("tables") or {}).items()}
    config = {str(k): str(v) for k, v in (manifest.get("config") or {}).items()}
    for i, a in enumerate(arts):
        version = a.after if i in use_after else a.before
        if a.kind == "sql":
            sql[a.target] = version
        elif a.kind == "config":
            config[a.target] = version
        else:
            tables[a.target] = version
    return ReplayState(sql=sql, config=config, tables=tables, pipeline=tuple(pipeline))


def _read(gw: ReadOnlyGateway, base: str, rel: str) -> str:
    return gw.read_text(str(PurePosixPath(base) / rel))
