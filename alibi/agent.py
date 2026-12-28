"""The Alibi state machine. Code moves between stages; the LLM only works inside INVESTIGATE and DIAGNOSE.

LOAD -> DETECT -> INVESTIGATE -> REPLAY -> DIAGNOSE -> (loop back to INVESTIGATE if evidence is thin)
     -> RECOMMEND -> REPORT -> stop. A person decides the rest; no stage after the recommendation exists.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from alibi import __version__
from alibi.budget import Budget, BudgetExceeded
from alibi.bundle.loader import load_bundle
from alibi.bundle.records import Bundle, unsettled
from alibi.config import PLAYBOOK_DIR, REPO_ROOT, AlibiConfig
from alibi.detect.detector import Detection, detect
from alibi.detect.stats import MetricIndex
from alibi.diagnose.citations import Claim, check_claims
from alibi.diagnose.confidence import Confidence, level_for
from alibi.gateway import LocalDirAdapter, ReadOnlyGateway, SourceAdapter
from alibi.investigate.leads import follow_lead
from alibi.investigate.lineage import Lineage, norm
from alibi.investigate.questions import answer
from alibi.investigate.suspects import (
    SYMPTOM_SOURCES,
    Suspect,
    explained_bursts,
    extract_suspects,
    only_close_in_time,
    run_checks,
)
from alibi.investigate.timeline import TimelineEntry, build_timeline, describe, window
from alibi.investigate.tools import TOOL_DESCRIPTIONS, ToolContext, call_tool
from alibi.llm import heuristic
from alibi.llm.client import LLMClient
from alibi.llm.prompts import neutralise, prompt_hashes
from alibi.llm.provider import Provider
from alibi.llm.schemas import DiagnosisOut, HypothesesOut, ToolPlanOut
from alibi.playbooks import PlaybookSet, load_playbooks
from alibi.remediate.plan import recommend, summary_for_trace
from alibi.replay import sandbox
from alibi.replay.runner import ReplayResult, run_replay
from alibi.report.package import Recommendation, ReviewRequest
from alibi.timeutil import iso
from alibi.trace import Trace

OUTLIVED_POINTS = 2  # healthy measurements that show that an earlier change did no harm by itself
MAX_PROBLEMS_SHOWN = 20
MISSING_IMPACT = {
    "changes": "No change history: commits, config, schema and deploys before onset cannot be examined, so any root cause would be a guess.",
    "lineage": "No lineage: cannot tell which components are upstream of the symptom; lineage checks are unavailable.",
    "metrics": "No metric history: the signal cannot be baselined and component outputs cannot be checked.",
    "logs": "No logs: error bursts and service messages cannot be examined.",
    "run_history": "No run history: job failures and job-level control comparisons are unavailable.",
    "replay_material": "No replay material: suspects cannot be proven by undo/inject; the best possible level is SUPPORTED.",
    "maintenance_calendar": "No maintenance calendar: planned work cannot be ruled out as the reason for the signal.",
    "service_catalog": "No service catalog: business impact (tiers, customer-facing outputs, SLAs) is unknown; severity uses deviation, SLA breach and downstream spread only.",
}


@dataclass
class Options:
    config: AlibiConfig
    provider: Provider | None = None
    use_replay: bool = True
    playbook_dir: Path = PLAYBOOK_DIR

    @property
    def mode(self) -> str:
        if self.provider is None:
            return "reduced_no_llm" if self.use_replay else "reduced_no_llm_no_replay"
        if not self.use_replay:
            return "no_replay"
        return "model_when_needed" if self.when_needed else "full"

    @property
    def when_needed(self) -> bool:
        return self.config.llm.use == "when_needed"


@dataclass
class Run:
    source: Path | SourceAdapter  # a bundle folder, or another read-only source
    opts: Options
    trace: Trace = field(default_factory=Trace)
    started: float = field(default_factory=time.monotonic)
    cpu_started: float = field(default_factory=time.process_time)
    worker_cpu_started: float = field(default_factory=lambda: sandbox.WORKER_USAGE["cpu_seconds"])
    gw: ReadOnlyGateway | None = None
    bundle: Bundle | None = None
    graph: Lineage = field(default_factory=Lineage)
    index: MetricIndex | None = None
    det: Detection | None = None
    suspects: list[Suspect] = field(default_factory=list)
    timeline: list[TimelineEntry] = field(default_factory=list)
    hypotheses: list[dict[str, str]] = field(default_factory=list)
    replay: ReplayResult = field(default_factory=lambda: ReplayResult("not_run", "replay not run"))
    leader: Suspect | None = None
    joint: list[str] = field(default_factory=list)
    tied: Suspect | None = None  # fits the evidence exactly as well as the leader
    confidence: Confidence = field(default_factory=lambda: Confidence("UNKNOWN", "investigation did not complete"))
    diagnosis: DiagnosisOut | None = None
    removed_claims: list[dict[str, str]] = field(default_factory=list)
    loops: list[dict[str, object]] = field(default_factory=list)
    lookback_hours: int = 0
    llm: LLMClient | None = None
    playbooks: PlaybookSet | None = None
    stop_reason: str | None = None
    recommendation: Recommendation | None = None
    rehearsal_runs: int = 0
    model_lead: bool = False  # asked as a last resort, the model picked a line that passed every check
    model_unasked: bool = False  # the model was needed, but no line of evidence could be put to it
    review_request: ReviewRequest | None = None  # set when a person sent an earlier package back

    def __post_init__(self) -> None:
        self.budget = Budget(self.opts.config.budget)
        self.lookback_hours = self.opts.config.investigate.lookback_hours
        if self.opts.provider is not None:
            self.llm = LLMClient(self.opts.provider, self.opts.config.llm, self.budget, self.trace)

    # ---------------------------------------------------------------------------------------------------
    def execute(self) -> None:
        cfg = self.opts.config
        try:
            self._load()
            self._detect()
            for loop in range(cfg.budget.max_investigation_loops + 1):
                self._investigate(loop)
                if loop == 0 or self.loops:
                    self._replay()
                thin = self._diagnose()
                if not thin or loop == cfg.budget.max_investigation_loops:
                    break
                self.budget.loops += 1
                self.lookback_hours *= 2
                reason = f"evidence thin ({self.confidence.rule}); widening lookback to {self.lookback_hours} h"
                self.loops.append({"loop": loop + 1, "reason": reason})
                self.trace.step("diagnose", "loop_back", reason, loop=loop + 1)
            self._ask_model_if_needed()
        except BudgetExceeded as exc:
            self.stop_reason = str(exc)
            self.trace.step("control", "budget_exhausted", "reporting the best supported result so far", limit=exc.limit)
            if self.det is not None and self.suspects and self.diagnosis is None:
                self._decide()
                self._write_diagnosis(self._heuristic_diagnosis())
        self._recommend()

    def _model_always(self) -> bool:
        return self.llm is not None and not self.opts.when_needed

    def _ask_model_if_needed(self) -> None:
        if self.llm is None or not self.opts.when_needed or self.det is None:
            return
        only_errors = self.leader is not None and self.leader.source in SYMPTOM_SOURCES
        settled = self.leader is not None and self.tied is None and not only_errors
        if self.det.verdict != "incident" or settled:
            self.trace.step("investigate", "model_not_needed", "the checks reached a result without it")
            return
        asked = self.llm.calls + self.llm.failures
        self.model_lead = follow_lead(self)
        if self.llm.calls + self.llm.failures == asked:
            self.trace.step("investigate", "model_not_asked", "no line of evidence could be put to the model")
            self.model_unasked = True
        if self.model_lead:
            self._diagnose()

    def add_suspect(self, s: Suspect) -> None:
        """A suspect found after the first pass gets exactly the same checks as the others."""
        assert self.bundle and self.det and self.index and self.playbooks
        run_checks(s, self.bundle, self.det, self.graph, self.index, self.opts.config)
        s.playbook = self.playbooks.classify(s.kind, s.summary)[0].id
        self.suspects.append(s)

    # --- LOAD ------------------------------------------------------------------------------------------
    def _load(self) -> None:
        self.gw = ReadOnlyGateway(LocalDirAdapter(self.source) if isinstance(self.source, Path) else self.source)
        self.bundle = load_bundle(self.gw, self.source.name)
        self.playbooks = load_playbooks(self.opts.playbook_dir)
        present = self.bundle.present()
        self.trace.step(
            "load",
            "bundle_loaded",
            "files classified by name and content",
            files=len(self.bundle.files),
            present=[k for k, v in present.items() if v],
            missing=[k for k, v in present.items() if not v],
            problems=self.bundle.problems[:20],
            flagged=len(self.gw.flags),
        )

    # --- DETECT ----------------------------------------------------------------------------------------
    def _detect(self) -> None:
        assert self.bundle is not None and self.gw is not None
        self.graph = Lineage.build(self.bundle.lineage)
        self.index = MetricIndex(self.bundle.metrics, self.opts.config.detect)
        self.det = detect(self.bundle, self.index, self.graph, self.gw.store, self.opts.config.detect)
        self.trace.step(
            "detect",
            "verdict",
            self.det.reason,
            verdict=self.det.verdict,
            onset=iso(self.det.onset),
            evidence_ids=self.det.evidence,
            grouped_alerts=self.det.grouped_alerts,
        )

    # --- INVESTIGATE -----------------------------------------------------------------------------------
    def _investigate(self, loop: int) -> None:
        assert self.bundle and self.det and self.index and self.gw and self.playbooks
        self.budget.check_time()
        cfg = self.opts.config.model_copy(
            update={"investigate": self.opts.config.investigate.model_copy(update={"lookback_hours": self.lookback_hours})}
        )
        obs = self.bundle.signal.observed_at if self.bundle.signal else None
        lo, hi = window(self.det.onset, obs, self.lookback_hours)
        before = {s.id for s in self.suspects}
        self.suspects = extract_suspects(self.bundle, self.det, self.graph, self.index, self.gw.store, cfg)
        texts = self._suspect_texts()
        for s in self.suspects:
            run_checks(s, self.bundle, self.det, self.graph, self.index, cfg)
            book, why = self.playbooks.classify(s.kind, texts.get(s.id, s.summary))
            s.playbook = book.id
            if s.id not in before:
                self.trace.step(
                    "investigate",
                    "suspect_opened",
                    f"{s.source}; playbook {book.id} ({why})",
                    suspect=s.id,
                    evidence_ids=s.evidence,
                    checks={k: c.result for k, c in s.checks.items()},
                    score=s.score,
                )
        sig = self.bundle.signal
        explained_bursts(self.suspects, self.det.signal_node if sig and sig.kind == "job_failure" else None)
        self.timeline = build_timeline(self.bundle, lo, hi, self._metric_entries())
        self.trace.step(
            "investigate",
            "timeline_built",
            "all sources normalised to UTC",
            entries=len(self.timeline),
            window=[iso(lo), iso(hi)],
            loop=loop,
        )
        ranked = self.ranked()
        if not ranked:
            self.hypotheses = []
            self.trace.step("investigate", "no_suspects", "nothing changed before the onset that the bundle records")
        elif self._model_always():
            self._llm_investigate(ranked)
        else:
            self._playbook_evidence(ranked)
            hyp = heuristic.hypotheses(ranked, self.opts.config.investigate.max_hypotheses)
            self._set_hypotheses(hyp, "reduced mode: hypotheses from code-ranked suspects")

    def ranked(self) -> list[Suspect]:
        onset = self.det.onset if self.det else None

        def key(s: Suspect) -> tuple:
            closeness = abs((onset - s.ts).total_seconds()) if onset and s.ts else 1e12
            return (-s.score, closeness, s.id)

        return sorted(self.suspects, key=key)

    def _suspect_texts(self) -> dict[str, str]:
        assert self.bundle is not None
        texts = {}
        changes = {c.id: c for c in self.bundle.changes}
        for s in self.suspects:
            c = changes.get(s.id)
            parts = [s.summary, s.kind, " ".join(c.files) if c else "", (c.diff[:4000] if c else "")]
            texts[s.id] = "\n".join(parts)
        return texts

    def _metric_entries(self) -> list[TimelineEntry]:
        out = []
        for s in self.suspects:
            if s.source == "data_shift" and s.ts:
                out.append(TimelineEntry(s.ts, s.ts_raw, "metrics", "metric_shift", s.component, s.summary[:300], s.evidence[0]))
        if self.det and self.det.onset and self.det.series:
            out.append(
                TimelineEntry(
                    self.det.onset,
                    None,
                    "metrics",
                    "symptom_onset",
                    self.det.series.component,
                    f"{self.det.series.label()} abnormal from here",
                    self.det.evidence[0],
                )
            )
        return out

    def _playbook_evidence(self, ranked: list[Suspect]) -> None:
        """Reduced mode's tool use: pull the evidence each leading suspect's playbook says to look at first."""
        assert self.playbooks and self.gw and self.bundle and self.index
        ctx = ToolContext(self.gw, self.bundle, self.index, self.budget, self.trace)
        done: set[str] = set()
        for s in ranked[:3]:
            for item in self.playbooks.get(s.playbook).evidence_first:
                pattern = item.get("search")
                if not pattern or pattern in done:
                    continue
                done.add(pattern)
                result = call_tool(
                    ctx, "investigate", "search", {"pattern": pattern}, f"playbook {s.playbook}: {item.get('why', '')}"
                )
                comp = (s.component or "").lower()
                for hit in result.get("hits", []):
                    if comp and comp in str(hit["text"]).lower() and hit["evidence_id"] not in s.extra_evidence:
                        s.extra_evidence.append(str(hit["evidence_id"]))

    def _llm_investigate(self, ranked: list[Suspect]) -> None:
        assert self.llm and self.det and self.gw and self.bundle and self.index
        ctx = ToolContext(self.gw, self.bundle, self.index, self.budget, self.trace)
        out = self.llm.ask(
            "hypotheses.v1",
            HypothesesOut,
            "investigate",
            tools=TOOL_DESCRIPTIONS,
            symptom=self.det.symptom,
            detection=self.det.reason,
            suspects=self._suspects_text(ranked[:12]),
            timeline=self._timeline_text(60),
        )
        valid_ids = {s.id for s in self.suspects}
        if out is not None:
            out.hypotheses = [h for h in out.hypotheses if h.suspect_id in valid_ids]
        if out is None or not out.hypotheses:
            self._set_hypotheses(
                heuristic.hypotheses(ranked, self.opts.config.investigate.max_hypotheses),
                "LLM reply unusable; fell back to code-ranked hypotheses",
            )
            return
        self._set_hypotheses(out, "LLM proposed hypotheses")
        results = [self._run_calls(ctx, out.tool_calls)]
        for _ in range(2):
            remaining = self.opts.config.budget.max_tool_calls - self.budget.tool_calls
            if remaining <= 0:
                break
            plan = self.llm.ask(
                "tool_plan.v1",
                ToolPlanOut,
                "investigate",
                tools=TOOL_DESCRIPTIONS,
                hypotheses=json.dumps(self.hypotheses, indent=1),
                results="\n".join(results)[-12000:],
                remaining=str(remaining),
            )
            if plan is None or plan.done or not plan.tool_calls:
                self.trace.step("investigate", "tool_loop_done", plan.reason if plan else "no valid plan")
                break
            results.append(self._run_calls(ctx, plan.tool_calls))

    def _run_calls(self, ctx: ToolContext, calls: list) -> str:
        chunks = []
        for c in calls[:6]:
            r = call_tool(ctx, "investigate", c.tool, c.args, c.reason)
            chunks.append(json.dumps({"tool": c.tool, "args": c.args, "result": r}, default=str)[:3000])
        return "\n".join(chunks)

    def _set_hypotheses(self, out: HypothesesOut, reason: str) -> None:
        self.hypotheses = [h.model_dump() | {"status": "open"} for h in out.hypotheses]
        self.trace.step("investigate", "hypotheses", reason, opened=[h.suspect_id for h in out.hypotheses])

    # --- REPLAY ----------------------------------------------------------------------------------------
    def _replay(self) -> None:
        assert self.gw and self.bundle
        if not self.opts.use_replay:
            self.replay = ReplayResult("not_run", "replay disabled for this run (comparison mode)")
            return
        if not self.bundle.replay_files:
            self.replay = ReplayResult("not_available", "no replay material in the bundle")
            self.trace.step("replay", "skipped", self.replay.detail)
            return
        if self.det is None or self.det.verdict != "incident":
            self.replay = ReplayResult("not_run", "not an incident; nothing to replay")
            return
        self.budget.check_time()
        observed = self._observed_value()
        median = (self.det.baseline or {}).get("median") if self.det else None
        self.replay = run_replay(
            self.gw,
            self.bundle.replay_files,
            self.suspects,
            self.graph,
            observed,
            self.opts.config,
            median if isinstance(median, float) else None,
            self._failing_job_error(),
            self._sandbox_deadline(),
        )
        self.trace.step(
            "replay",
            "replay_done",
            self.replay.detail,
            status=self.replay.status,
            broken=self.replay.broken_value,
            healthy=self.replay.healthy_value,
            faithful=self.replay.faithful,
            results=[
                {"suspect": r.suspect_id, "undo": r.undo_recovery, "inject": r.inject_recreation} for r in self.replay.per_suspect
            ],
            pairs=self.replay.pairs,
        )

    def _observed_value(self) -> float | None:
        """The value production showed: the signal's own, or else the data point the detector judged."""
        assert self.bundle
        sig = self.bundle.signal
        if sig is None or sig.value is not None:
            return sig.value if sig else None
        if not (self.det and self.det.series and self.index and sig.observed_at):
            return None
        point = self.index.point_at(self.det.series, sig.observed_at)
        return point.value if point else None

    def _failing_job_error(self) -> str | None:
        """What the job in the alert stopped with, so that a replay can look for exactly this error."""
        assert self.bundle and self.det
        sig = self.bundle.signal
        if sig is None or sig.kind != "job_failure":
            return None
        broke = [r for r in self.bundle.runs if r.error and self.graph.resolve(r.job) == self.det.signal_node]
        broke = [r for r in broke if r.started_at and (sig.observed_at is None or r.started_at <= sig.observed_at)]
        return max(broke, key=lambda r: r.started_at).error if broke else None

    def _sandbox_deadline(self) -> float:
        """Keep a reserve so the steps after a sandbox run, and the report, still fit inside the time budget."""
        reserve = min(10.0, 0.1 * self.budget.wall_limit)
        return time.monotonic() + max(0.0, self.budget.remaining_seconds() - reserve)

    # --- DIAGNOSE --------------------------------------------------------------------------------------
    def _diagnose(self) -> bool:
        """Returns True when evidence is too thin and another investigation loop could help."""
        assert self.det
        self.budget.check_time()
        if self.det.verdict == "false_alarm":
            self.leader, self.confidence = None, Confidence("NOT_APPLICABLE", f"false alarm: {self.det.reason}")
            self._write_diagnosis(None)
            return False
        self._decide()
        if self._model_always() and self.det.verdict == "incident":
            assert self.llm
            out = self.llm.ask(
                "diagnosis.v1",
                DiagnosisOut,
                "diagnose",
                level=self.confidence.level,
                rule=self.confidence.rule,
                symptom=self.det.symptom,
                leader=self.leader.id if self.leader else "none",
                suspects=self._suspects_text(self.ranked()[:10]),
                replay=self._replay_text(),
                evidence=self._evidence_text(),
            )
            if out is None:
                self.trace.step("diagnose", "fallback", "LLM diagnosis unusable; templated diagnosis used")
            self._write_diagnosis(out or self._heuristic_diagnosis())
        else:
            self._write_diagnosis(self._heuristic_diagnosis())
        thin = self.det.verdict == "incident" and self.confidence.level == "UNKNOWN" and bool(self.bundle and self.bundle.changes)
        return thin and self.lookback_hours < 24 * 14

    def _decide(self) -> None:
        """Pick the leading suspect and set the confidence level. Code only."""
        assert self.det
        thr = self.opts.config.confidence.replay_threshold
        self.joint, self.tied = [], None
        if self.det.verdict != "incident":
            self.leader, self.confidence = None, Confidence("UNKNOWN", f"verdict is {self.det.verdict}: {self.det.reason}")
            return
        by_id = {s.id: s for s in self.suspects}
        passing = [r for r in self.replay.per_suspect if r.passes and r.suspect_id in by_id] if self.replay.faithful else []
        if passing:
            best = max(passing, key=lambda r: min(r.undo_recovery, r.inject_recreation))
            self.leader = by_id[best.suspect_id]
            self.confidence = level_for(self.leader, self.replay, thr)
            return
        pair = next((p for p in self.replay.pairs if p.get("passes")), None) if self.replay.faithful else None
        if pair:
            a, b = pair["suspects"]
            self.leader, self.joint = by_id[a], [b]
            self.confidence = level_for(self.leader, self.replay, thr, pair)
            return
        hard = ("timing", "lineage", "control")
        candidates = [s for s in self.ranked() if not any(s.checks[k].result == "against" for k in hard)]
        replayed_out = {r.suspect_id for r in self.replay.per_suspect if self.replay.faithful and r.undo_recovery < 0.2}
        candidates = [s for s in candidates if s.id not in replayed_out]
        if candidates and self._is_only_the_failure(candidates[0]):
            self.leader = None
            self.confidence = Confidence("UNKNOWN", "the errors of the failing job say that it failed, not why")
            return
        self.leader = candidates[0] if candidates else None
        self.confidence = level_for(self.leader, self.replay, thr)
        equal = self._told_apart_by_nothing(candidates)
        if self.confidence.level == "UNKNOWN":
            self.leader = None
        elif equal:
            self.leader = None
            names = ", ".join(equal[:4])
            text = f"{len(equal)} changes came just before the failure and nothing tells them apart: {names}"
            self.confidence = Confidence("UNKNOWN", text)
        elif len(candidates) > 1 and candidates[1].score == candidates[0].score:
            first, second = candidates[:2]
            if self._outlived(first, second):
                self.leader, self.confidence = second, level_for(second, self.replay, thr)
                return
            if self._outlived(second, first):
                return
            self.tied = second
            self.confidence = Confidence(
                "SUSPECTED",  # two suspects that fit equally well can't both be well supported
                f"tied on evidence with {self.tied.id}, which is not ruled out; {self.confidence.rule}",
            )

    def _told_apart_by_nothing(self, candidates: list[Suspect]) -> list[str]:
        """The changes that fit as well as the leader, when all that speaks for it is that it came just before."""
        assert self.det and self.index
        if not candidates or not only_close_in_time(candidates[0]) or self.det.series is None:
            return []
        first = candidates[0]
        near = self.index.cadence(self.det.series) / 4  # a daily figure can't order two changes of the same evening
        equal = [
            s
            for s in candidates
            if s.score == first.score
            or (s.source in ("change", "event") and s.ts and first.ts and abs(s.ts - first.ts) <= near and not s.against())
        ]
        equal = [s for s in equal if s is first or not self._outlived(s, first)]
        return [s.id for s in equal] if len(equal) > 1 else []

    def _outlived(self, earlier: Suspect, later: Suspect) -> bool:
        """The metric was still healthy after ``earlier`` and broke only after ``later``, so the later one fits better."""
        assert self.det and self.index
        if self.det.series is None or not earlier.ts or not later.ts or earlier.ts >= later.ts:
            return False
        between = [p for p in self.index.series(self.det.series) if earlier.ts < p.ts <= later.ts]
        if len(between) < OUTLIVED_POINTS:
            return False
        found = self.index.analyse(self.det.series, earlier.ts, later.ts, None)
        return found.n_points >= OUTLIVED_POINTS and not found.anomalous

    def _is_only_the_failure(self, s: Suspect) -> bool:
        """The failing job's own error is the symptom. It is a cause only when it states a reason."""
        assert self.det and self.playbooks
        sig = self.bundle.signal if self.bundle else None
        own = s.source in SYMPTOM_SOURCES and sig is not None and norm(s.component) == norm(sig.component)
        linked = "model" in s.checks and s.checks["model"].result == "for"
        return own and not linked and not self.playbooks.states_reason(s.summary)

    def _heuristic_diagnosis(self) -> DiagnosisOut:
        assert self.det and self.bundle
        sig_ev = self.det.evidence[0] if self.det.evidence else (self.bundle.signal.evidence_id if self.bundle.signal else "")
        chain: list[tuple[str, list[str]]] = []
        s = self.leader
        if s is not None:
            chain.append((f"{s.ts_raw or iso(s.ts)}: {s.summary}", s.evidence[:2]))
            if s.checks["output"].result == "for":
                chain.append((f"Output of {s.component} changed: {s.checks['output'].detail}", s.checks["output"].evidence[:2]))
            if s.checks["lineage"].result == "for":
                chain.append(
                    (f"Lineage carries the change downstream: {s.checks['lineage'].detail}", s.checks["lineage"].evidence[:2])
                )
            rep = next((r for r in self.replay.per_suspect if r.suspect_id == s.id), None)
            if rep and self.replay.evidence_id:
                chain.append(
                    (
                        f"Replay: undo recovered {rep.undo_recovery:.0%}, inject recreated {rep.inject_recreation:.0%}",
                        [self.replay.evidence_id],
                    )
                )
        chain.append((f"Symptom: {self.det.symptom}", [sig_ev]))
        return heuristic.diagnosis(s, self.det.symptom, sig_ev, chain, [], self.confidence.rule)

    def _write_diagnosis(self, out: DiagnosisOut | None) -> None:
        """Run the citation checker over whatever was written and apply its consequences."""
        assert self.gw
        self._replay_evidence()
        if out is None:
            self.diagnosis = None
            return
        if self.leader is not None and out.root_cause_suspect_id != self.leader.id:
            self.trace.step(
                "diagnose",
                "writer_disagreed",
                "writer named a different root cause than code; code's choice kept",
                writer=out.root_cause_suspect_id,
                code=self.leader.id,
            )
            out = self._heuristic_diagnosis()
        claims: list[Claim] = []
        if out.root_cause_suspect_id:
            claims.append(
                Claim(
                    "root_cause",
                    out.what,
                    out.root_cause_evidence_ids,
                    [(out.root_cause_quote.evidence_id, out.root_cause_quote.text)] if out.root_cause_quote else [],
                    out.root_cause_suspect_id,
                )
            )
        for step in out.causal_chain:
            claims.append(
                Claim("chain", step.text, step.evidence_ids, [(step.quote.evidence_id, step.quote.text)] if step.quote else [])
            )
        for r in out.rejected:
            claims.append(Claim("rejection", r.reason, r.evidence_ids, ref=r.suspect_id))
        checked = check_claims(claims, self.gw.store)
        self.removed_claims = [{"text": c.text[:300], "reason": why} for c, why in checked.removed]
        for c, why in checked.removed:
            self.trace.step("diagnose", "claim_removed", why, role=c.role)
        out.causal_chain = [st for st in out.causal_chain if any(c.text == st.text for c in checked.kept if c.role == "chain")]
        out.rejected = [r for r in out.rejected if any(c.ref == r.suspect_id and c.role == "rejection" for c in checked.kept)]
        if out.root_cause_suspect_id and not checked.root_cause_ok:
            self.confidence = Confidence("UNKNOWN", "the root cause claim failed the citation check, so no root cause is named")
            self.leader = None
            out.root_cause_suspect_id = None
        self.diagnosis = out
        self.trace.step(
            "diagnose",
            "diagnosis",
            self.confidence.rule,
            level=self.confidence.level,
            root_cause=self.leader.id if self.leader else None,
            claims_kept=len(checked.kept),
            claims_removed=len(checked.removed),
        )
        self._close_hypotheses()

    # --- RECOMMEND ---------------------------------------------------------------------------------------
    def _recommend(self) -> None:
        """Propose what a person could change, with its rehearsal, risks and rollback. Code only, and it runs nothing."""
        self.recommendation = recommend(self, self._sandbox_deadline())
        rec = self.recommendation
        self.trace.step("recommend", "recommendation", rec.headline, **summary_for_trace(rec))
        if self.review_request is not None:
            if self.gw:
                self.review_request.question = self.gw.masker.mask(self.review_request.question)
            self.review_request.answers = answer(self)
            for a in self.review_request.answers:
                self.trace.step("recommend", "reviewer_answered", a.answer, subject=a.subject, evidence_ids=a.evidence_ids)
        self.trace.step(
            "recommend",
            "human_gate",
            "the agent stops here and waits for a person; it has no way to apply a change",
            state="awaiting_review",
            changes_applied=False,
        )

    def _replay_evidence(self) -> None:
        assert self.gw
        if self.replay.broken_value is None or self.replay.evidence_id:
            return
        lines = [
            f"replay broken={self.replay.broken_value:.4g} healthy={self.replay.healthy_value:.4g} observed={self.replay.observed_value}"
        ]
        lines += [
            f"{r.suspect_id}: undo={r.undo_value:.4g} ({r.undo_recovery:.0%}) inject={r.inject_value:.4g} ({r.inject_recreation:.0%})"
            for r in self.replay.per_suspect
        ]
        self.replay.evidence_id = self.gw.store.derived("replay", "\n".join(lines), [])

    def _close_hypotheses(self) -> None:
        for h in self.hypotheses:
            if self.leader and h["suspect_id"] == self.leader.id:
                h["status"] = "confirmed" if self.confidence.level in ("PROVEN", "SUPPORTED") else "leading"
            else:
                h["status"] = "closed"
        self.trace.step(
            "diagnose", "hypotheses_closed", "", closed=[h["suspect_id"] for h in self.hypotheses if h["status"] == "closed"]
        )

    # --- text views for prompts --------------------------------------------------------------------------
    def _suspects_text(self, suspects: list[Suspect]) -> str:
        rows = []
        for s in suspects:
            # Bundle text may sit outside a wrapper here, so none of it may open or close one.
            checks = neutralise("; ".join(f"{k}={c.result}: {c.detail}" for k, c in s.checks.items() if c.detail))
            head = neutralise(f"id={s.id} kind={s.kind} component={s.component}")
            rows.append(
                f"- {head} at={iso(s.ts)} evidence={s.all_evidence()[:4]}\n"
                f"  summary: <untrusted_data>{neutralise(s.summary[:300])}</untrusted_data>\n  checks: {checks}"
            )
        return "\n".join(rows)

    def _timeline_text(self, n: int) -> str:
        return "\n".join(neutralise(f"{describe(e)} ({e.evidence_id})") for e in self.timeline[-n:])

    def _replay_text(self) -> str:
        r = self.replay
        if r.broken_value is None:
            return f"{r.status}: {r.detail}"
        rows = [f"status={r.status} faithful={r.faithful} broken={r.broken_value:.4g} healthy={r.healthy_value:.4g}"]
        rows += [
            f"{x.suspect_id}: undo recovers {x.undo_recovery:.0%}, inject recreates {x.inject_recreation:.0%}"
            for x in r.per_suspect
        ]
        return "\n".join(rows)

    def _evidence_text(self) -> str:
        assert self.gw
        ids: list[str] = []
        for s in self.ranked()[:6]:
            ids += s.all_evidence()[:6]
        ids += self.det.evidence if self.det else []
        out = []
        for eid in dict.fromkeys(ids):
            item = self.gw.store.resolve(eid)
            if item:
                out.append(f"[{eid}] {item.text[:400]}")
        return "\n".join(out)

    # --- facts for the package ---------------------------------------------------------------------------
    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def compute_usage(self) -> dict[str, object]:
        """CPU time of this run and the peak memory of the process (FAQ Q78). Measured, not estimated."""
        # The replay sandbox runs in a worker process, so its CPU time and memory are added from what it reported.
        worker_cpu = sandbox.WORKER_USAGE["cpu_seconds"] - self.worker_cpu_started
        out: dict[str, object] = {"cpu_seconds": round(time.process_time() - self.cpu_started + worker_cpu, 3)}
        try:
            import resource

            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            # ru_maxrss is bytes on macOS and kilobytes on Linux.
            own = peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024
            out["peak_memory_mb"] = round(max(own, sandbox.WORKER_USAGE["peak_memory_mb"]), 1)
            out["peak_memory_scope"] = (
                "the larger of the agent process and its replay worker (each includes earlier runs in the same process)"
            )
        except (ImportError, OSError):
            out["peak_memory_mb"] = None
            out["peak_memory_scope"] = "not available on this platform"
        out["gpu"] = "none used"
        return out

    def dependencies(self) -> dict[str, object]:
        """Upstream and downstream components of the alerting component, nearest first, from lineage."""
        node = self.det.signal_node if self.det else None
        if not node or node not in self.graph.names:
            return {"upstream": [], "downstream": [], "basis": "no lineage for the alerting component"}
        up = [{"component": self.graph.display(n), "hops": d} for n, d in self.graph.upstream(node) if d > 0]
        down = [{"component": self.graph.display(n), "hops": d} for n, d in self.graph.downstream(node)]
        return {"upstream": up, "downstream": down, "basis": f"lineage around {self.graph.display(node)}"}

    def assumptions(self) -> list[dict[str, str]]:
        """What the conclusion relies on that the evidence did not confirm. Shown apart from confirmed findings."""
        out: list[dict[str, str]] = []
        if self.bundle is None:
            return out
        for src in self.bundle.assumed_utc_sources:
            out.append({"assumption": f"timestamps in {src} are UTC", "basis": "they carry no time zone"})
        for src in sorted(self.bundle.used_local_time):
            basis = "they carry no time zone, and other files in the evidence state that zone"
            out.append({"assumption": f"timestamps in {src} are in the local time zone of the other files", "basis": basis})
        present = self.bundle.present()
        if not present.get("lineage", True):
            out.append(
                {"assumption": "the alerting component is where the problem shows first", "basis": "no lineage to look upstream"}
            )
        if not present.get("maintenance_calendar", True):
            out.append({"assumption": "no planned maintenance covered the signal", "basis": "no maintenance calendar"})
        sig = self.bundle.signal
        if self.det and self.det.verdict == "incident" and self.det.baseline is None and sig and sig.kind == "metric":
            out.append({"assumption": "the alert threshold reflects normal behaviour", "basis": "no metric history to baseline"})
        if self.leader is not None and self.confidence.level in ("SUPPORTED", "SUSPECTED"):
            out.append(
                {
                    "assumption": f"{self.leader.id} caused the symptom",
                    "basis": f"{self.confidence.level}: consistent with the evidence but not proven by replay",
                }
            )
        if self.opts.provider is None:
            out.append({"assumption": "templated hypotheses cover the likely causes", "basis": "reduced mode, no language model"})
        return out

    def missing(self) -> list[dict[str, str]]:
        if self.bundle is None:
            return [{"item": "bundle", "impact": "the bundle could not be loaded"}]
        out = []
        present = self.bundle.present()
        if not present["signal"]:
            out.append({"item": "signal", "impact": "No signal found: there is nothing to investigate."})
        for k, impact in MISSING_IMPACT.items():
            if not present.get(k, True):
                out.append({"item": k.replace("_", " "), "impact": impact})
        if self.bundle.replay_files and self.replay.status in ("failed", "unfaithful"):
            out.append({"item": "faithful replay", "impact": f"Replay could not be used: {self.replay.detail}"})
        if self.replay.status == "partial":
            out.append({"item": "complete replay", "impact": f"Some of the replay did not run: {self.replay.detail}"})
        for p in self.replay.pairs:
            if "error" in p:
                out.append({"item": f"replay of {' + '.join(p['suspects'])}", "impact": f"the pair did not run: {p['error']}"})
        for sid in self.replay.not_replayable:
            s = next((x for x in self.suspects if x.id == sid), None)
            if s and s.status != "rejected" and self.replay.status not in ("not_available", "not_run"):
                out.append({"item": f"replay material for {sid}", "impact": "this suspect could not be undone or injected"})
        out += self._skipped()
        if self.diagnosis:
            out += [{"item": m.item, "impact": m.impact} for m in self.diagnosis.missing_evidence]
        if self.stop_reason:
            out.append({"item": "budget", "impact": f"investigation stopped early: {self.stop_reason}"})
        return out

    def _skipped(self) -> list[dict[str, str]]:
        """Input that was not read or could not be used, so that the report does not look complete when it is not."""
        assert self.bundle
        problems = self.bundle.problems
        out = [{"item": "unread input", "impact": problem} for problem in problems[:MAX_PROBLEMS_SHOWN]]
        if len(problems) > MAX_PROBLEMS_SHOWN:
            more = f"{len(problems) - MAX_PROBLEMS_SHOWN} more; all are listed in the package's bundle notes"
            out.append({"item": "unread input", "impact": more})
        for path in self.gw.truncated if self.gw else []:
            impact = f"{path} is over the size limit; only its first and last lines were read"
            out.append({"item": "rest of a truncated file", "impact": impact})
        for note in self.det.notes if self.det else []:
            item = note.removeprefix("missing: ")
            out.append({"item": item, "impact": "the signal could not be judged against it"})
        open_runs = sum(unsettled(r.status) for r in self.bundle.runs)
        if open_runs:
            impact = (
                f"{open_runs} of {len(self.bundle.runs)} runs are still running or have no readable status; "
                "they are not counted as successes by the suspect checks"
            )
            out.append({"item": "outcome of unfinished runs", "impact": impact})
        return out

    def reproducibility(self) -> dict[str, object]:
        assert self.playbooks is not None or self.bundle is None
        deps = {}
        for name in ("pydantic", "duckdb", "typer", "jinja2", "pyyaml"):
            try:
                deps[name] = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                deps[name] = "not installed"
        llm = self.opts.config.llm
        return {
            "alibi_version": __version__,
            "config_digest": self.opts.config.digest(),
            "replay_threshold": self.opts.config.confidence.replay_threshold,
            "seed": self.opts.config.seed,
            "prompt_hashes": prompt_hashes(),
            "playbook_hashes": self.playbooks.digests() if self.playbooks else {},
            "llm": {
                "provider": self.opts.provider.name if self.opts.provider else "none",
                "model": self.opts.provider.model if self.opts.provider else None,
                "temperature": llm.temperature,
                "max_retries": llm.max_retries,
            },
            "python": platform.python_version(),
            "dependencies": deps,
            "bundle_digest": self._bundle_digest(),
            "git_commit": _git_commit(),
        }

    def _bundle_digest(self) -> str | None:
        if self.gw is None:
            return None
        h = hashlib.sha256()
        for rel in self.gw.list_files():
            h.update(rel.encode())
            try:
                h.update(self.gw.adapter.read_bytes(rel)[0])
            except (OSError, ValueError):  # a file that could not be read still changes the digest, and is not fatal
                h.update(b"\0unreadable")
        return h.hexdigest()[:16]

    def blast_radius(self) -> dict[str, object]:
        node = self.det.signal_node if self.det else None
        if not node or node not in self.graph.names:
            return {"components": [], "count": 0, "basis": "no lineage for the alerting component", "evidence_ids": []}
        down = self.graph.downstream(node)
        ev = sorted(
            {
                self.graph.evidence[(u, d)]
                for u in [node, *[n for n, _ in down]]
                for d in self.graph.down.get(u, ())
                if (u, d) in self.graph.evidence
            }
        )[:3]
        return {
            "components": [self.graph.display(n) for n, _ in down],
            "count": len(down),
            "basis": f"downstream of {self.graph.display(node)} in the lineage",
            "evidence_ids": ev,
        }


def _git_commit() -> str | None:
    head = REPO_ROOT / ".git" / "HEAD"
    if not head.is_file():
        return None
    ref = head.read_text().strip()
    if ref.startswith("ref: "):
        path = REPO_ROOT / ".git" / ref[5:]
        return path.read_text().strip()[:12] if path.is_file() else None
    return ref[:12]
