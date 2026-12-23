"""Turn a finished Run into the Package, then write package.json, report.html and trace.jsonl."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alibi.agent import Run
from alibi.detect.detector import FAILED
from alibi.investigate.lineage import norm
from alibi.investigate.suspects import Suspect
from alibi.report.html import render_html
from alibi.report.package import (
    ChainStepOut,
    CheckOut,
    EvidenceOut,
    Package,
    ReplayOut,
    ReplaySuspectOut,
    RootCauseOut,
    SuspectOut,
    TimelineOut,
)
from alibi.timeutil import iso

MODE_NOTES = {
    "full": "Full Alibi: LLM hypotheses and prose, code checks, replay.",
    "no_replay": "Alibi without replay (comparison mode): replay was deliberately not run.",
    "reduced_no_llm": "REDUCED MODE (--no-llm): no language model was used. Hypotheses and prose are templated by code. "
    "Detection, checks, replay and confidence rules are unchanged.",
    "reduced_no_llm_no_replay": "REDUCED MODE (--no-llm) and replay disabled (comparison mode).",
}
MAX_TIMELINE = 200
MINOR_SHARE = 0.02  # a replayed suspect explaining at least this share of the symptom is reported as a contributor


def build_package(run: Run) -> Package:
    det, bundle, gw = run.det, run.bundle, run.gw
    sig = bundle.signal if bundle else None
    _assign_statuses(run)
    suspects = [_suspect_out(s) for s in run.ranked()]
    root = None
    if run.leader is not None and run.diagnosis is not None:
        d = run.diagnosis
        root = RootCauseOut(
            suspect_id=run.leader.id,
            kind=run.leader.kind,
            component=run.leader.component,
            summary=run.leader.summary,
            what=d.what,
            where=d.where,
            why=d.why,
            evidence_ids=list(dict.fromkeys(d.root_cause_evidence_ids or run.leader.evidence)),
        )
    chain = [
        ChainStepOut(text=s.text, evidence_ids=s.evidence_ids) for s in (run.diagnosis.causal_chain if run.diagnosis else [])
    ]
    timeline = _timeline(run)
    replay = _replay_out(run)
    severity = _severity(run)
    cited = _cited_ids(run, suspects, chain, timeline, root)
    cited += [
        e
        for e in [
            *severity["evidence_ids"],
            *(run.det.grouped_alerts if run.det else []),
            *(run.det.duplicate_alerts if run.det else []),
        ]
        if e not in cited
    ]
    evidence = _evidence(run, cited)
    domain = _domain(run)
    pkg = Package(
        incident={
            "id": f"{bundle.name if bundle else run.bundle_dir.name}",
            "bundle": run.bundle_dir.name,
            "signal": {
                "kind": sig.kind if sig else None,
                "name": sig.name if sig else None,
                "component": sig.component if sig else None,
                "metric": sig.metric if sig else None,
                "segment": sig.segment if sig else None,
                "value": sig.value if sig else None,
                "threshold": sig.threshold if sig else None,
                "observed_at_utc": iso(sig.observed_at) if sig else None,
                "observed_at_original": sig.observed_at_raw if sig else None,
                "evidence_id": sig.evidence_id if sig else None,
            },
            "generated_at_utc": iso(datetime.now(UTC)),
        },
        mode=run.opts.mode,  # type: ignore[arg-type]
        mode_note=MODE_NOTES[run.opts.mode] + _fallback_note(run),
        verdict=det.verdict if det else "insufficient_data",  # type: ignore[arg-type]
        verdict_reason=det.reason if det else (run.stop_reason or "bundle could not be analysed"),
        verdict_evidence=det.evidence if det else [],
        domain=domain,
        severity=severity,
        first_affected_component=_first_affected(run),
        symptom={
            "text": det.symptom if det else "",
            "series": det.series.label() if det and det.series else None,
            "onset_utc": iso(det.onset) if det else None,
            "baseline": det.baseline if det else None,
            "relative_deviation": round(det.deviation, 4) if det and det.deviation is not None else None,
        },
        root_cause=root,
        causal_chain=chain,
        confidence={
            "level": run.confidence.level,
            "rule": run.confidence.rule,
            "replay_threshold": run.opts.config.confidence.replay_threshold,
            "set_by": "code (alibi/diagnose/confidence.py); the LLM cannot set it",
            "joint_with": run.joint,
        },
        contributors=[
            {"suspect_id": s.id, "summary": s.summary, "reason": s.reason} for s in run.suspects if s.status == "contributor"
        ],
        rejected_suspects=[
            {"suspect_id": s.id, "summary": s.summary, "reason": s.reason, "evidence_ids": s.all_evidence()[:4]}
            for s in run.ranked()
            if s.status == "rejected"
        ],
        suspects=suspects,
        hypotheses=run.hypotheses,
        replay=replay,
        missing_evidence=run.missing(),
        flagged_text=[
            {
                "evidence_id": f.evidence_id,
                "rule": f.rule,
                "excerpt": f.excerpt[:200],
                "effect": "none: bundle text cannot change tools, budget, confidence rules or output path",
            }
            for f in (gw.flags if gw else [])
        ],
        removed_claims=run.removed_claims,
        timeline=timeline,
        blast_radius=run.blast_radius(),
        dependencies=run.dependencies(),
        alerts={
            "grouped": det.grouped_alerts if det else [],
            "duplicates": det.duplicate_alerts if det else [],
            "unrelated": det.unrelated_alerts if det else [],
        },
        assumptions=run.assumptions(),
        loops=run.loops,
        evidence=evidence,
        budget={
            "wall_clock_limit_s": run.budget.wall_limit,
            "hard_ceiling_s": run.opts.config.budget.hard_ceiling_seconds,
            "max_tool_calls": run.opts.config.budget.max_tool_calls,
            "max_tokens": run.opts.config.budget.max_tokens,
            "max_loops": run.opts.config.budget.max_investigation_loops,
            "exhausted": run.budget.exhausted,
            "stopped_early": run.stop_reason,
        },
        usage={
            "mode": run.opts.mode,
            "provider": run.opts.provider.name if run.opts.provider else "none",
            "model": run.opts.provider.model if run.opts.provider else None,
            "tokens_in": run.budget.tokens_in,
            "tokens_out": run.budget.tokens_out,
            "llm_calls": run.llm.calls if run.llm else 0,
            "llm_failed_asks": run.llm.failures if run.llm else 0,  # fell back to code-only output for that step
            "llm_truncated_replies": run.llm.truncated if run.llm else 0,
            "reasoning_tokens": run.llm.reasoning_tokens if run.llm else 0,
            "quota_exhausted": run.llm.quota_exhausted if run.llm else False,
            "tool_calls": run.budget.tool_calls,
            "sandbox_runs": run.replay.runs,
            "wall_seconds": round(run.elapsed(), 3),
            **run.compute_usage(),
        },
        reproducibility=run.reproducibility(),
        bundle_notes={
            "files": [{"path": f.path, "kind": f.kind, "reason": f.reason} for f in (bundle.files if bundle else [])],
            "problems": bundle.problems if bundle else [],
            "assumed_utc_sources": bundle.assumed_utc_sources if bundle else [],
            "masked": gw.masker.stats() if gw else {},
        },
    )
    return pkg


def _assign_statuses(run: Run) -> None:
    by_rep = {r.suspect_id: r for r in run.replay.per_suspect}
    leader = run.leader.id if run.leader else None
    effects = {n for n, _ in run.graph.downstream(run.leader.node)} if run.leader and run.leader.node else set()
    for s in run.suspects:
        rep = by_rep.get(s.id) if run.replay.faithful else None
        if s.id == leader:
            s.status, s.reason = "root_cause", run.confidence.rule
            continue
        if s.id in run.joint:
            s.status, s.reason = "contributor", "jointly proven with the root cause by pair replay"
            continue
        if rep is not None and max(rep.undo_recovery, rep.inject_recreation) >= MINOR_SHARE and leader:
            s.status = "contributor"
            s.reason = (
                f"real but minor: undo recovers {rep.undo_recovery:.0%} and inject recreates "
                f"{rep.inject_recreation:.0%} of the symptom"
            )
            if s.loudness:
                s.reason += f"; its {s.loudness} error lines are real but explain little of the symptom"
            continue
        if s.source == "data_shift" and run.leader and run.leader.node and s.node in effects:
            s.status, s.reason = "rejected", f"this output shift is an effect of the root cause {leader}, which is upstream of it"
            continue
        if rep is not None:
            s.status = "rejected"
            s.reason = f"has an alibi: undo recovers {rep.undo_recovery:.0%}, inject recreates {rep.inject_recreation:.0%} of the symptom"
            continue
        against = s.against()
        if against:
            order = ["timing", "lineage", "control", "output"]
            k = next(x for x in order + against if x in against)
            s.status, s.reason = "rejected", f"{k}: {s.checks[k].detail}"
            if s.loudness:
                s.reason += f" ({s.loudness} error lines: real, but not the cause)"
        elif leader:
            s.status, s.reason = (
                "rejected",
                f"weaker evidence than {leader} (score {s.score:g} vs {run.leader.score:g}); not ruled out",
            )
        else:
            s.status, s.reason = "open", "not ruled out; evidence insufficient to decide"


def _suspect_out(s: Suspect) -> SuspectOut:
    return SuspectOut(
        id=s.id,
        kind=s.kind,
        source=s.source,
        component=s.component,
        ts_utc=iso(s.ts),
        ts_original=s.ts_raw,
        summary=s.summary[:500],
        playbook=s.playbook or "generic",
        checks={k: CheckOut(result=c.result, detail=c.detail, evidence_ids=c.evidence) for k, c in s.checks.items()},  # type: ignore[arg-type]
        score=s.score,
        loudness=s.loudness,
        status=s.status,
        reason=s.reason,
        evidence_ids=s.all_evidence()[:8],  # type: ignore[arg-type]
    )


def _timeline(run: Run) -> list[TimelineOut]:
    entries = run.timeline
    if len(entries) > MAX_TIMELINE:
        keep = [e for e in entries if not e.kind.startswith("log:")]
        logs = [e for e in entries if e.kind.startswith("log:")]
        onset = run.det.onset if run.det else None
        if onset:
            logs.sort(key=lambda e: abs((e.ts - onset).total_seconds()))
        entries = sorted(keep + logs[: max(0, MAX_TIMELINE - len(keep))], key=lambda e: e.ts)[-MAX_TIMELINE:]
    return [
        TimelineOut(
            ts_utc=iso(e.ts),
            ts_original=e.ts_raw,
            source=e.source,
            kind=e.kind,
            component=e.component,
            text=e.text,
            evidence_id=e.evidence_id,
        )
        for e in entries
    ]


def _replay_out(run: Run) -> ReplayOut | None:
    r = run.replay
    return ReplayOut(
        status=r.status,
        detail=r.detail,
        threshold=run.opts.config.confidence.replay_threshold,
        broken_value=r.broken_value,
        healthy_value=r.healthy_value,
        observed_value=r.observed_value,
        faithful=r.faithful,
        per_suspect=[ReplaySuspectOut(**vars(x)) for x in r.per_suspect],
        pairs=r.pairs,
        not_replayable=r.not_replayable,
        unmatched_manifest_entries=r.unmatched,
        sandbox_runs=r.runs,
    )


def _cited_ids(
    run: Run, suspects: list[SuspectOut], chain: list[ChainStepOut], timeline: list[TimelineOut], root: RootCauseOut | None
) -> list[str]:
    ids: list[str] = list(run.det.evidence if run.det else [])
    if root:
        ids += root.evidence_ids
    for c in chain:
        ids += c.evidence_ids
    for s in suspects:
        ids += s.evidence_ids
        for c in s.checks.values():
            ids += c.evidence_ids
    ids += [t.evidence_id for t in timeline]
    if run.gw:
        ids += [f.evidence_id for f in run.gw.flags]
    if run.replay.evidence_id:
        ids.append(run.replay.evidence_id)
    return list(dict.fromkeys(i for i in ids if i))


def _evidence(run: Run, ids: list[str]) -> list[EvidenceOut]:
    if run.gw is None:
        return []
    out = []
    for eid in ids:
        item = run.gw.store.resolve(eid)
        if item is None:
            continue
        ctx = run.gw.store.context(eid)
        out.append(
            EvidenceOut(
                id=eid,
                source=item.source,
                kind=item.kind,
                text=item.text[:2000],
                line_start=item.line_start,
                line_end=item.line_end,
                context_start=ctx[0] if ctx else None,
                context=[ln[:400] for ln in ctx[1]] if ctx else [],
                derived_from=list(item.derived_from),
            )
        )
    return out


def _domain(run: Run) -> dict[str, str]:
    pb = run.playbooks
    if pb is None:
        return {"id": "generic", "name": "unclassified", "basis": "playbooks not loaded"}
    if run.leader is not None:
        b = pb.get(run.leader.playbook)
        return {"id": b.id, "name": b.name, "basis": f"class of the root cause {run.leader.id}"}
    top = run.ranked()[:1]
    if top and run.det and run.det.verdict == "incident":
        b = pb.get(top[0].playbook)
        return {
            "id": b.id,
            "name": b.name,
            "basis": f"tentative: class of the highest-ranked suspect {top[0].id}; no root cause named",
        }
    return {"id": pb.fallback.id, "name": pb.fallback.name, "basis": "no root cause; not classified"}


CRITICAL_TIERS = ("tier1", "tier-1", "tier 1", "t1", "critical", "p0", "p1", "high")


def _business_impact(run: Run) -> list[dict[str, Any]]:
    """Catalog entries for the alerting component and everything downstream of it (what the business loses)."""
    bundle, det = run.bundle, run.det
    if bundle is None or not bundle.catalog:
        return []
    affected = {norm(c) for c in run.blast_radius()["components"]}  # type: ignore[union-attr]
    if det and det.signal_node:
        affected.add(norm(run.graph.display(det.signal_node)))
    if bundle.signal and bundle.signal.component:
        affected.add(norm(bundle.signal.component))
    out = []
    for e in bundle.catalog:
        if norm(e.component) in affected:
            critical = bool(e.tier and e.tier.strip().lower() in CRITICAL_TIERS)
            out.append(
                {
                    "component": e.component,
                    "tier": e.tier,
                    "customer_facing": e.customer_facing,
                    "sla": e.sla,
                    "impact": e.impact,
                    "critical": critical or bool(e.customer_facing),
                    "evidence_id": e.evidence_id,
                }
            )
    return out


def _describe_business(b: dict[str, Any]) -> str:
    facts = [b["tier"], "customer-facing" if b["customer_facing"] else None, f"SLA {b['sla']}" if b["sla"] else None]
    return f"{b['component']} ({', '.join(x for x in facts if x) or 'catalogued'})"


def _severity(run: Run) -> dict[str, Any]:
    """Severity from business impact, SLA/threshold breach and downstream spread. Every input is named in the reason."""
    det, bundle = run.det, run.bundle
    if det is None or det.verdict != "incident":
        return {
            "level": "SEV4",
            "reason": f"not an incident ({det.verdict if det else 'not analysed'})",
            "business_impact": [],
            "evidence_ids": [],
        }
    sig = bundle.signal if bundle else None
    radius = run.blast_radius()
    spread = int(radius["count"])  # type: ignore[call-overload]
    impact = abs(det.deviation) if det.deviation is not None else None
    breach = None
    if sig and sig.value is not None and sig.threshold is not None:
        breach = sig.value < sig.threshold if (sig.direction or "drop") == "drop" else sig.value > sig.threshold
    business = _business_impact(run)
    critical = [b for b in business if b["critical"]]
    parts = [
        f"relative deviation {impact:.0%}" if impact is not None else "deviation unknown",
        "SLA/threshold breached" if breach else ("threshold not breached" if breach is False else "no threshold given"),
        f"{spread} downstream component(s)",
    ]
    if business:
        parts.append("business impact: " + ", ".join(_describe_business(b) for b in business))
    elif bundle is not None and not bundle.catalog:
        parts.append("business impact unknown (no service catalog)")
    else:
        parts.append("no catalogued component affected")
    if sig and sig.kind == "job_failure":
        parts.append("job failure")
    duration = _duration_hours(run)
    parts.append(f"disrupted for {duration:.1f} h before the signal" if duration is not None else "duration unknown (no onset)")
    fresh = _freshness(run)
    if fresh is not None:
        parts.append(f"data freshness: {fresh['text']}")
    if breach and (critical or (impact or 0) >= 0.3 or spread >= 3):
        level = "SEV1"
    elif breach or critical or (impact or 0) >= 0.15 or (sig and sig.kind == "job_failure" and spread >= 1):
        level = "SEV2"
    else:
        level = "SEV3"
    if level == "SEV3" and duration is not None and duration >= LONG_DISRUPTION_HOURS:
        level = "SEV2"
        parts.append(f"raised to SEV2: disruption longer than {LONG_DISRUPTION_HOURS:g} h")
    evidence = [
        e
        for e in [
            det.evidence[0] if det.evidence else None,
            *radius["evidence_ids"],  # type: ignore[misc]
            *[b["evidence_id"] for b in business],
            fresh["evidence_id"] if fresh else None,
        ]
        if e
    ]
    return {
        "level": level,
        "reason": "; ".join(parts),
        "business_impact": business,
        "duration_hours": round(duration, 2) if duration is not None else None,
        "data_freshness": fresh,
        "evidence_ids": evidence,
    }


LONG_DISRUPTION_HOURS = 6.0  # a disruption this long is at least SEV2 (FAQ Q46: duration of the disruption)


def _duration_hours(run: Run) -> float | None:
    """Hours from the detected onset to the signal. None when either is unknown."""
    det, sig = run.det, run.bundle.signal if run.bundle else None
    if det is None or det.onset is None or sig is None or sig.observed_at is None:
        return None
    return max(0.0, (sig.observed_at - det.onset).total_seconds() / 3600)


def _freshness(run: Run) -> dict[str, Any] | None:
    """How stale the inputs of the alerting component were: of the jobs upstream of it, the one whose last
    successful run before the signal is oldest. None when there is no run history on that path."""
    bundle, det = run.bundle, run.det
    sig = bundle.signal if bundle else None
    if bundle is None or det is None or sig is None or sig.observed_at is None or not bundle.runs:
        return None
    node = det.signal_node
    if not node or node not in run.graph.names:
        return None
    upstream = {n for n, d in run.graph.upstream(node) if d > 0}
    latest: dict[str, Any] = {}
    for r in bundle.runs:
        job = run.graph.resolve(r.job) or norm(r.job)
        if job not in upstream or not r.ended_at or r.ended_at > sig.observed_at:
            continue
        if any(f in r.status.lower() for f in FAILED):
            continue
        if job not in latest or r.ended_at > latest[job].ended_at:
            latest[job] = r
    if not latest:
        return None
    stalest = min(latest.values(), key=lambda r: r.ended_at)
    age = (sig.observed_at - stalest.ended_at).total_seconds() / 3600
    return {
        "job": stalest.job,
        "last_success_utc": iso(stalest.ended_at),
        "age_hours": round(age, 2),
        "text": f"stalest upstream input {stalest.job} last refreshed {age:.1f} h before the signal",
        "evidence_id": stalest.evidence_id,
    }


def _first_affected(run: Run) -> dict[str, str | None]:
    if run.leader is not None and run.confidence.level in ("PROVEN", "SUPPORTED", "SUSPECTED"):
        return {"name": run.leader.component, "basis": f"component of the root cause ({run.confidence.level})"}
    shifts = [s for s in run.suspects if s.source in ("data_shift", "run_failures") and s.ts]
    if shifts:
        first = min(shifts, key=lambda s: s.ts)
        return {"name": first.component, "basis": "earliest abnormal component upstream of the symptom (no root cause named)"}
    node = run.det.signal_node if run.det else None
    if run.graph.empty:
        return {"name": node, "basis": "alerting component; no lineage, so upstream components could not be examined"}
    return {"name": run.graph.display(node) if node else None, "basis": "alerting component; nothing upstream was found abnormal"}


def write_outputs(run: Run, out_dir: Path) -> Package:
    pkg = build_package(run)
    out_dir.mkdir(parents=True, exist_ok=True)
    data = pkg.model_dump(mode="json")
    (out_dir / "package.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out_dir / "report.html").write_text(
        render_html(json.loads((out_dir / "package.json").read_text(encoding="utf-8"))), encoding="utf-8"
    )
    run.trace.step("report", "written", "package.json validated; report.html rendered from it", out=str(out_dir.name))
    run.trace.write(out_dir / "trace.jsonl")
    return pkg


def _fallback_note(run: Any) -> str:
    if run.llm is None or not run.llm.failures:
        return ""
    return (
        f" WARNING: {run.llm.failures} model step(s) failed and used the code-only (reduced-mode) output instead;"
        " see llm_error / llm_gave_up in trace.jsonl."
    )
