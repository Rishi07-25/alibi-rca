"""Run the comparison versions on one incident set and score them against ground truth.

Versions run without a model: alibi (reduced mode, with replay), alibi_no_replay (reduced mode), loudest_error.
With a provider, also alibi_llm and plain_llm. The held-out set is checked against FROZEN.json first.
"""

from __future__ import annotations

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


def evaluate_set(
    data: Path, out: Path, cfg: AlibiConfig, repeats: int = 5, no_llm: bool = True, provider: Provider | None = None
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
            else:
                shutil.rmtree(target, ignore_errors=True)
        stability.setdefault("alibi", []).append(len(set(keys)) == 1)

        pkg_nr = investigate(bundle, out / "alibi_no_replay" / name, Options(config=cfg, use_replay=False))
        add("alibi_no_replay", truth, from_package(pkg_nr))
        add("loudest_error", truth, loudest_error(pkg_nr))

        if provider is not None:
            pkg_llm = investigate(bundle, out / "alibi_llm" / name, Options(config=cfg, provider=provider))
            add("alibi_llm", truth, from_package(pkg_llm))
            add("plain_llm", truth, plain_llm(bundle, provider, cfg))

    summary = {v: summarise(r) for v, r in rows.items()}
    for v, flags in stability.items():
        summary[v]["stable_over_repeats"] = [sum(flags), len(flags), max(1, repeats)]
    result = {
        "set": data.name,
        "mode": "reduced (no LLM)" if provider is None else f"with model {provider.name}/{provider.model}",
        "note": "Simulated incidents from this project's own generator. Not real production incidents.",
        "summary": summary,
        "rows": rows,
    }
    (out / "results.json").write_text(json.dumps(result, indent=1) + "\n")
    md = render_markdown(result)
    (out / "results.md").write_text(md)
    return md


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
    return "\n".join(lines) + "\n"
