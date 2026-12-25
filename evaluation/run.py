"""Run the comparison versions on one incident set and score them against ground truth.

Versions run without a model: alibi (reduced mode, with replay), alibi_no_replay (reduced mode), loudest_error.
With a provider, also alibi_llm, plain_llm and alibi_llm_no_replay (in that order, so the most important ones finish
first when a free quota is tight). The held-out set is checked against FROZEN.json first.

Model runs are cached per incident under <out>/_llm_cache, so a run stopped by a quota can be resumed with --resume
without calling the model again for incidents already done. An incident where any model step failed and Alibi fell
back to its code-only path is counted as a fallback and listed; it is never reported as a model result alone.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import AlibiConfig
from alibi.llm.provider import Provider
from alibi.report.package import Package
from evaluation.baselines import loudest_error, plain_llm
from evaluation.remediation import render_recommendations, score_recommendation, summarise_recommendations
from evaluation.score import Prediction, score_one, summarise
from simulator.sets import verify_frozen


def from_package(pkg: Package) -> Prediction:
    by_id = {s.id: s for s in pkg.suspects}
    ids = ([pkg.root_cause.suspect_id] if pkg.root_cause else []) + list(pkg.confidence.get("joint_with") or [])
    named = [
        {"id": i, "component": by_id[i].component if i in by_id else None, "kind": by_id[i].kind if i in by_id else None}
        for i in dict.fromkeys(ids)
    ]
    cited: list[str] = list(pkg.verdict_evidence)
    if pkg.root_cause:
        cited += pkg.root_cause.evidence_ids
    for step in pkg.causal_chain:
        cited += step.evidence_ids
    for item in pkg.contributors + pkg.rejected_suspects:
        cited += item.get("evidence_ids") or []
    known = {e.id for e in pkg.evidence}
    return Prediction(
        pkg.verdict,
        pkg.confidence.get("level"),
        named,
        cited=len(cited),
        cited_resolved=sum(1 for c in cited if c in known),
        seconds=float(pkg.usage.get("wall_seconds") or 0.0),
        tokens=int(pkg.usage.get("tokens_in") or 0) + int(pkg.usage.get("tokens_out") or 0),
    )


def _fell_back(pkg: Package) -> bool:
    u = pkg.usage
    return bool(u.get("llm_failed_asks")) or not u.get("llm_calls")


def evaluate_set(
    data: Path,
    out: Path,
    cfg: AlibiConfig,
    repeats: int = 5,
    no_llm: bool = True,
    provider: Provider | None = None,
    llm_repeats: int = 1,
    resume: bool = False,
) -> str:
    if not (data / "bundles").is_dir():
        raise FileNotFoundError(f"no bundles under {data}; run `alibi generate` first")
    if (data / "FROZEN.json").exists():
        changed = verify_frozen(data)
        if changed:
            raise RuntimeError(f"{data} no longer matches FROZEN.json: {changed[:5]}")
    if no_llm:
        provider = None
    out.mkdir(parents=True, exist_ok=True)
    truths = {p.stem: json.loads(p.read_text()) for p in sorted((data / "truth").glob("*.json"))}
    rows: dict[str, list[dict[str, Any]]] = {}
    stability: dict[str, list[bool]] = {}
    fallbacks: dict[str, list[str]] = {}
    recommendations: list[dict[str, Any]] = []
    llm_totals: dict[str, dict[str, int]] = {}
    stopped: str | None = None
    cache = out / "_llm_cache"

    def add(version: str, truth: dict[str, Any], pred: Prediction) -> None:
        rows.setdefault(version, []).append(score_one(truth, pred))

    for name, truth in truths.items():
        bundle = data / "bundles" / name
        # Alibi, reduced mode, repeated to measure stability. Only the first run's outputs are kept.
        keys = []
        for r in range(max(1, repeats)):
            target = out / "alibi" / name if r == 0 else Path(tempfile.mkdtemp(prefix="alibi-repeat-"))
            pkg = investigate(bundle, target, Options(config=cfg))
            pred = from_package(pkg)
            keys.append(pred.key())
            if r == 0:
                add("alibi", truth, pred)
                recommendations.append(score_recommendation(truth, pkg))
            else:
                shutil.rmtree(target, ignore_errors=True)
        stability.setdefault("alibi", []).append(len(set(keys)) == 1)

        pkg_nr = investigate(bundle, out / "alibi_no_replay" / name, Options(config=cfg, use_replay=False))
        add("alibi_no_replay", truth, from_package(pkg_nr))
        add("loudest_error", truth, loudest_error(pkg_nr))

        if provider is not None and stopped is None:
            stopped = _run_llm_versions(
                name, bundle, truth, out, cache, cfg, provider, llm_repeats, resume, add, stability, fallbacks, llm_totals
            )

    summary = {v: summarise(r) for v, r in rows.items()}
    for v, flags in stability.items():
        summary[v]["stable_over_repeats"] = [sum(flags), len(flags), max(1, repeats)]
    for v, names in fallbacks.items():
        if v in summary:
            summary[v]["llm_fallbacks"] = [len(names), summary[v]["n"]]
            summary[v]["llm_fallback_incidents"] = names
    for v, totals in llm_totals.items():
        if v in summary:
            summary[v]["llm_totals"] = totals
    result = {
        "set": data.name,
        "mode": "reduced (no LLM)" if provider is None else f"with model {provider.name}/{provider.model}",
        "incomplete": stopped,
        "note": "Simulated incidents from this project's own generator. Not real production incidents.",
        "summary": summary,
        "rows": rows,
        "recommendation_summary": summarise_recommendations(recommendations),
        "recommendations": recommendations,
    }
    (out / "results.json").write_text(json.dumps(result, indent=1) + "\n")
    md = render_markdown(result)
    (out / "results.md").write_text(md)
    return md


def _run_llm_versions(
    name: str,
    bundle: Path,
    truth: dict[str, Any],
    out: Path,
    cache: Path,
    cfg: AlibiConfig,
    provider: Provider,
    llm_repeats: int,
    resume: bool,
    add: Any,
    stability: dict[str, list[bool]],
    fallbacks: dict[str, list[str]],
    llm_totals: dict[str, dict[str, int]],
) -> str | None:
    """Run the model versions for one incident. Returns a reason when a quota stops the run, else None."""
    from evaluation.score import Prediction

    for version in ("alibi_llm", "plain_llm", "alibi_llm_no_replay"):
        cached = cache / version / f"{name}.json"
        if resume and cached.is_file():
            rec = json.loads(cached.read_text())
        else:
            rec = _one_llm_version(version, name, bundle, out, cfg, provider, llm_repeats)
            if rec["quota"]:
                return f"provider quota reached at {name} / {version}; resume with --resume"
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(rec, indent=1) + "\n")
        add(version, truth, Prediction(**rec["pred"]))
        if rec.get("stable") is not None:
            stability.setdefault(version, []).append(rec["stable"])
        fb = fallbacks.setdefault(version, [])
        if rec["fallback"]:
            fb.append(name)
        t = llm_totals.setdefault(version, {"llm_calls": 0, "tokens_in": 0, "tokens_out": 0, "tool_calls": 0, "failed_asks": 0})
        for k in t:
            t[k] += int(rec["usage"].get(k, 0))
    return None


def _one_llm_version(
    version: str, name: str, bundle: Path, out: Path, cfg: AlibiConfig, provider: Provider, llm_repeats: int
) -> dict[str, Any]:
    if version == "plain_llm":
        stats: dict[str, Any] = {}
        pred = plain_llm(bundle, provider, cfg, stats=stats)
        return {
            "pred": dataclasses.asdict(pred),
            "fallback": bool(stats.get("failed_asks")) or not stats.get("llm_calls"),
            "quota": bool(stats.get("quota_exhausted")),
            "stable": None,
            "usage": stats,
        }
    use_replay = version == "alibi_llm"
    keys, first, quota, fell = [], None, False, False
    for r in range(max(1, llm_repeats) if use_replay else 1):
        target = out / version / name if r == 0 else Path(tempfile.mkdtemp(prefix="alibi-llm-repeat-"))
        pkg = investigate(bundle, target, Options(config=cfg, provider=provider, use_replay=use_replay))
        quota = quota or bool(pkg.usage.get("quota_exhausted"))
        fell = fell or _fell_back(pkg)
        keys.append(from_package(pkg).key())
        if r == 0:
            first = pkg
        else:
            shutil.rmtree(target, ignore_errors=True)
    assert first is not None
    u = first.usage
    return {
        "pred": dataclasses.asdict(from_package(first)),
        "fallback": fell,
        "quota": quota,
        "stable": (len(set(keys)) == 1) if use_replay and llm_repeats > 1 else None,
        "usage": {
            "llm_calls": u.get("llm_calls", 0),
            "tokens_in": u.get("tokens_in", 0),
            "tokens_out": u.get("tokens_out", 0),
            "tool_calls": u.get("tool_calls", 0),
            "failed_asks": u.get("llm_failed_asks", 0),
        },
    }


def _f(pair: list[int] | None) -> str:
    if not pair or pair[1] == 0:
        return "n/a"
    return f"{pair[0]}/{pair[1]}"


def render_markdown(result: dict[str, Any]) -> str:
    lines = [
        f"# Results: {result['set']} set, {result['mode']}",
        "",
        result["note"],
        "",
        *([f"**INCOMPLETE:** {result['incomplete']}", ""] if result.get("incomplete") else []),
        "| measure | " + " | ".join(result["summary"]) + " |",
        "|---|" + "---|" * len(result["summary"]),
    ]
    measures = [
        ("correct overall", "correct_overall"),
        ("root cause correct (real incidents)", "root_cause_correct"),
        ("root cause at least partly right", "root_cause_partly"),
        ("confidence level as expected", "level_matches_expected"),
        ("false alarms dismissed", "false_alarms_dismissed"),
        ("missing evidence -> UNKNOWN", "missing_evidence_unknown"),
        ("high confidence and wrong (lower is better)", "high_confidence_wrong"),
        ("cited evidence IDs that resolve", "claims_backed"),
        ("stable over repeats", "stable_over_repeats"),
        ("incidents where a model step fell back to code (LLM versions)", "llm_fallbacks"),
    ]
    for label, key in measures:
        cells = []
        for s in result["summary"].values():
            v = s.get(key)
            cells.append(_f(v[:2]) if isinstance(v, list) else "n/a")
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    for label, key in (("median seconds", "median_seconds"), ("median tokens", "median_tokens")):
        lines.append(f"| {label} | " + " | ".join(str(s.get(key)) for s in result["summary"].values()) + " |")
    lines += [
        "",
        "## Per incident",
        "",
        "| incident | version | verdict | level (expected) | named | correct |",
        "|---|---|---|---|---|---|",
    ]
    for version, rows in result["rows"].items():
        for r in rows:
            lines.append(
                f"| {r['incident']} | {version} | {r['verdict']} | {r['level']} ({r['expected_level']}) | "
                f"{', '.join(map(str, r['named'])) or '-'} | {'yes' if r['correct'] else 'no'} |"
            )
    if result.get("recommendations"):
        lines += render_recommendations(result["recommendations"])
    return "\n".join(lines) + "\n"
