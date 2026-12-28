"""Stage 3: undo and inject each replayable suspect in the sandbox. Code only, no LLM.

broken  = every change at its ``after`` version (what production is running)
healthy = every change at its ``before`` version
undo(S)   = broken with S at ``before``.   recovery   = (undo - broken) / (healthy - broken)
inject(S) = healthy with S at ``after``.   recreation = (inject - healthy) / (broken - healthy)
"""

from __future__ import annotations

import itertools
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

import duckdb
import yaml

from alibi.config import AlibiConfig
from alibi.gateway import AccessDenied, ReadOnlyGateway
from alibi.investigate.lineage import Lineage, norm
from alibi.investigate.suspects import Suspect
from alibi.replay.sandbox import LimitReached, OutOfTime, ReplayState, SandboxError, is_same_error, run_metric

HARD_CHECKS = ("timing", "lineage", "control")
SANDBOX_ERRORS = (SandboxError, duckdb.Error)  # loading a table raises DuckDB's own error
ACTIONS = {"revert_sql": "sql", "revert_config": "config", "restore_schema": None, "replace_partition": "table"}


class Unreadable(ValueError):
    """Replay material that is not of the shape it has to be."""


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
    same_error: str | None = None  # set when the symptom is a job that stops with this error, not a metric

    def state(self, use_after: set[int]) -> ReplayState:
        state = _state(self.gw, self.base, self.manifest, self.artifacts, use_after)
        return replace(state, same_error=self.same_error)

    def artifacts_for(self, suspect_id: str | None) -> set[int]:
        """Every file and setting that one change touched. They are undone together, as a revert would do."""
        return {i for i, a in enumerate(self.artifacts) if a.suspect_id == suspect_id}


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
    normal: float | None = None,
    error: str | None = None,
    deadline: float | None = None,
) -> ReplayResult:
    try:
        return _run_replay(gw, replay_files, suspects, graph, observed, cfg, deadline, normal, error)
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
    normal: float | None,
    error: str | None,
) -> ReplayResult:
    manifest_path = next(
        (f for f in replay_files if PurePosixPath(f).name in ("manifest.yaml", "manifest.yml", "manifest.json")), None
    )
    if manifest_path is None:
        return ReplayResult("not_available", "no replay manifest in the bundle")
    base = str(PurePosixPath(manifest_path).parent)
    try:
        manifest = _load_manifest(gw.read_text(manifest_path))
        arts, unmatched = _artifacts(gw, base, manifest, suspects, graph)
        metric_sql = (
            _read(gw, base, str(manifest["metric_query"]))
            if str(manifest["metric_query"]).endswith(".sql")
            else str(manifest["metric_query"])
        )
        kit = ReplayKit(gw, base, manifest, arts, metric_sql)
        everything = set(range(len(arts)))
        kit.state(everything), kit.state(set())  # refuses unusable material before anything runs
        cut = sorted(set(gw.truncated) & set(replay_files))
        if cut:
            raise Unreadable(f"cut off at the size limit: {', '.join(cut)}")
    except (Unreadable, RecursionError, yaml.YAMLError) as exc:
        return ReplayResult("failed", f"replay material unreadable: {type(exc).__name__}: {exc}")
    except (KeyError, TypeError, ValueError, AccessDenied, FileNotFoundError, SandboxError) as exc:
        return ReplayResult("failed", f"replay material unusable: {type(exc).__name__}: {exc}")
    open_ids = {s.id for s in suspects if not any(s.checks.get(k) and s.checks[k].result == "against" for k in HARD_CHECKS)}
    if not any(a.suspect_id in open_ids for a in arts):
        return ReplayResult(
            "skipped",
            "replay cannot separate the remaining suspects: none of them has replay material",
            unmatched=unmatched,
            not_replayable=sorted(open_ids),
        )
    res = ReplayResult("complete", "", unmatched=unmatched, kit=kit)
    res.not_replayable = [s.id for s in suspects if s.id not in {a.suspect_id for a in arts}]
    try:
        try:
            res.broken_value = run_metric(kit.state(everything), metric_sql, cfg.replay, deadline)
        except SANDBOX_ERRORS as exc:
            stopped = isinstance(exc, LimitReached)  # our limit is not production's error, whatever the words
            if stopped or observed is not None or not error or not is_same_error(error, str(exc)):
                raise
            kit.same_error, res.broken_value = error, 0.0
            res.detail = "the pipeline stops with the same error as in production (0), or runs to its end (1)"
        res.healthy_value = run_metric(kit.state(set()), metric_sql, cfg.replay, deadline)
        res.runs = 2
    except SANDBOX_ERRORS as exc:
        detail = f"pipeline did not run in the sandbox: {exc}"
        return ReplayResult("failed", detail, unmatched=unmatched, not_replayable=sorted(open_ids))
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
    elif kit.same_error:
        res.faithful = True  # reproducing production's own error is the comparison
    else:
        res.status, res.faithful = "unfaithful", False
        res.detail = "fidelity was not checked: there is no measured production value to compare the broken replay with"
        return res
    thr = cfg.confidence.replay_threshold
    if observed is not None and normal is not None and abs(normal - observed) > 1e-9:
        # Undoing every listed change has to bring the metric back to normal. If it does not, the "healthy" side of the
        # comparison is broken too, and a high score against it would prove nothing.
        back = (res.healthy_value - res.broken_value) / (normal - observed)
        if back < thr:
            res.status, res.faithful = "unfaithful", False
            res.detail = (
                f"without any of the listed changes the replay gives {res.healthy_value:.4g}, and normal is {normal:.4g}, "
                "so the cause is not among the changes that can be replayed"
            )
            return res
    replayable = list(dict.fromkeys(a.suspect_id for a in arts if a.suspect_id))
    for n, sid in enumerate(replayable):
        own = kit.artifacts_for(sid)
        a = arts[min(own)]
        try:
            undo = run_metric(kit.state(everything - own), metric_sql, cfg.replay, deadline)
            inject = run_metric(kit.state(own), metric_sql, cfg.replay, deadline)
        except SANDBOX_ERRORS as exc:
            res.status = "partial"
            res.detail += f"{sid}: replay failed ({exc}). "
            res.not_replayable.append(sid)
            continue
        except OutOfTime as exc:
            res.status = "partial"
            res.detail += f"stopped before all suspects were replayed: {exc}. "
            res.not_replayable += replayable[n:]
            return res
        res.runs += 2
        rec = (undo - res.broken_value) / (res.healthy_value - res.broken_value)
        rcr = (inject - res.healthy_value) / (res.broken_value - res.healthy_value)
        res.per_suspect.append(
            SuspectReplay(
                sid,
                a.action,
                ", ".join(arts[i].target for i in sorted(own)),
                undo,
                inject,
                round(rec, 4) + 0.0,
                round(rcr, 4) + 0.0,
                rec >= thr and rcr >= thr,
            )
        )
    if not any(r.passes for r in res.per_suspect):
        try:
            _pairs(kit, res, cfg, deadline)
        except OutOfTime as exc:
            res.status = "partial"
            res.detail += f"pair replay stopped: {exc}. "
    res.detail = res.detail or f"{len(res.per_suspect)} suspect(s) replayed, {res.runs} sandbox runs"
    return res


def _pairs(kit: ReplayKit, res: ReplayResult, cfg: AlibiConfig, deadline: float | None) -> None:
    metric_sql, everything = kit.metric_sql, set(range(len(kit.artifacts)))
    thr = cfg.confidence.replay_threshold
    contributing = [r for r in res.per_suspect if r.undo_recovery > 0.05 or r.inject_recreation > 0.05]
    for a, b in list(itertools.combinations(sorted(contributing, key=lambda r: -r.undo_recovery), 2))[: cfg.replay.max_pairs]:
        both = kit.artifacts_for(a.suspect_id) | kit.artifacts_for(b.suspect_id)
        try:
            undo = run_metric(kit.state(everything - both), metric_sql, cfg.replay, deadline)
            inject = run_metric(kit.state(both), metric_sql, cfg.replay, deadline)
        except SANDBOX_ERRORS as exc:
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


def _load_manifest(text: str) -> dict:
    """The manifest as a mapping of the expected shape. It is untrusted: nothing in it is expanded before this check."""
    if any(isinstance(event, yaml.AliasEvent) for event in yaml.parse(text, Loader=yaml.SafeLoader)):
        raise Unreadable("YAML aliases are not accepted")
    manifest = yaml.safe_load(text) or {}
    _shape(manifest, dict, "the manifest")
    for key in ("tables", "config"):
        section = manifest.get(key) or {}
        _shape(section, dict, key)
        _scalars(section.values(), key)
    for key in ("changes", "pipeline"):
        _shape(manifest.get(key) or [], list, key)
    _scalars(manifest.get("pipeline") or [], "pipeline")
    _scalars([manifest.get("metric_query"), manifest.get("config_table")], "metric_query and config_table")
    for entry in manifest.get("changes") or []:
        _shape(entry, dict, "each change")
        _scalars([v for k, v in entry.items() if k != "match"], "a change")
        match = entry.get("match")
        _scalars(match.values() if isinstance(match, dict) else [match], "match")
    return manifest


def _shape(value: object, kind: type, what: str) -> None:
    if not isinstance(value, kind):
        raise Unreadable(f"{what} must be a {'mapping' if kind is dict else 'list'}")


def _scalars(values: Iterable[object], what: str) -> None:
    if any(isinstance(v, dict | list | set) for v in values):
        raise Unreadable(f"{what} may hold only single values")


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
        component = str(m.get("component") or "")
        node, name = graph.resolve(component), norm(component)
        kind = norm(str(m.get("kind", "")))
        for s in suspects:
            # Without a lineage node, only the name can say that this is the same component.
            same = s.node == node if node is not None else bool(name) and norm(s.component) == name
            if same and (not kind or norm(s.kind) == kind):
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
    name = str(manifest.get("config_table") or "alibi_config")
    return ReplayState(sql=sql, config=config, tables=tables, pipeline=tuple(pipeline), config_table=name)


def _read(gw: ReadOnlyGateway, base: str, rel: str) -> str:
    return gw.read_text(str(PurePosixPath(base) / rel))
