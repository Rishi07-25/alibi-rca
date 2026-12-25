"""Copy the full Alibi outputs (package.json, report.html, trace.jsonl, patches) of every evaluated incident into
`outputs/<set>/<incident>/` and write `outputs/INDEX.md`, so reviewers can open any run without re-running it.

    python -m evaluation.export            # after `alibi evaluate` for the sets you want
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from alibi.config import REPO_ROOT

RESULTS = REPO_ROOT / "evaluation" / "results"
OUT = REPO_ROOT / "outputs"
FILES = ("package.json", "report.html", "trace.jsonl")
PATCHES = ("proposed_fix.patch", "rollback.patch")  # only when the recommendation is a change to a file
SETS = ("dev", "heldout", "heldout_v2", "heldout_v3", "heldout_v4", "heldout_v5")


def export(sets: tuple[str, ...] = SETS) -> Path:
    lines = [
        "# Outputs for every practice and evaluation incident",
        "",
        "All incidents are simulated (this project's generator). Runs are in reduced mode (no language model).",
        "Each folder holds the JSON package, the readable report and the step trace of the full Alibi version, and the",
        "proposed patches when there are any. Nothing was applied, and every package waits for a person.",
        "`outputs/llm` holds the earlier Level 1 runs with a model, in the old package format.",
        "Scores are in `docs/RESULTS.md`; ground truth stays under `evaluation/data/<set>/truth` (not in the bundles).",
        "",
    ]
    for name in sets:
        src = RESULTS / name / "alibi"
        if not src.is_dir():
            continue
        scores = json.loads((RESULTS / name / "results.json").read_text())["rows"]["alibi"]
        by_incident = {r["incident"]: r for r in scores}
        fixes = {r["incident"]: r for r in json.loads((RESULTS / name / "results.json").read_text())["recommendations"]}
        dest = OUT / name
        if dest.exists():
            shutil.rmtree(dest)
        lines += [
            f"## {name}",
            "",
            "| incident | verdict | root cause | level | cause correct | recommendation | risk | recommendation correct | report |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for inc in sorted(p.name for p in src.iterdir() if p.is_dir()):
            (dest / inc).mkdir(parents=True)
            for f in FILES + tuple(p for p in PATCHES if (src / inc / p).is_file()):
                shutil.copy2(src / inc / f, dest / inc / f)
            pkg = json.loads((src / inc / "package.json").read_text())
            rc = pkg["root_cause"]["suspect_id"] if pkg["root_cause"] else "-"
            joint = pkg["confidence"].get("joint_with") or []
            row = by_incident.get(inc, {})
            lines.append(
                f"| {inc} | {pkg['verdict']} | {' + '.join([rc, *joint])} | {pkg['confidence']['level']} | "
                f"{'yes' if row.get('correct') else 'no'} | {pkg['recommendation']['headline'].split('. ')[0].replace('|', '/')} | "
                f"{pkg['recommendation']['risk_level']['level']} | {'yes' if fixes.get(inc, {}).get('ok') else 'no'} | "
                f"[report]({name}/{inc}/report.html) |"
            )
        lines.append("")
    (OUT / "INDEX.md").write_text("\n".join(lines))
    return OUT / "INDEX.md"


def export_llm(sets: tuple[str, ...] = SETS) -> Path:
    """Model runs go to `outputs/llm/<set>/<version>/<incident>/`, apart from the reduced-mode outputs."""
    src_root, out_root = REPO_ROOT / "evaluation" / "results_llm", OUT / "llm"
    lines = [
        "# Outputs of the runs with a language model",
        "",
        "Simulated incidents. Model and token counts are in each package's `usage`. An incident listed as a fallback",
        "had at least one model step fail; that step used the code-only output, and it is not a model result.",
        "",
    ]
    for name in sets:
        res = src_root / name / "results.json"
        if not res.is_file():
            continue
        result = json.loads(res.read_text())
        lines += [f"## {name} ({result['mode']})", ""]
        if result.get("incomplete"):
            lines += [f"INCOMPLETE: {result['incomplete']}", ""]
        for version in ("alibi_llm", "alibi_llm_no_replay"):
            src = src_root / name / version
            if not src.is_dir():
                continue
            rows = {r["incident"]: r for r in result["rows"].get(version, [])}
            falls = set(result["summary"].get(version, {}).get("llm_fallback_incidents", []))
            dest = out_root / name / version
            if dest.exists():
                shutil.rmtree(dest)
            lines += [
                f"### {version}",
                "",
                "| incident | root cause | level | correct | fallback | tokens | report |",
                "|---|---|---|---|---|---|---|",
            ]
            for inc in sorted(p.name for p in src.iterdir() if p.is_dir()):
                (dest / inc).mkdir(parents=True)
                for f in FILES:
                    shutil.copy2(src / inc / f, dest / inc / f)
                pkg = json.loads((src / inc / "package.json").read_text())
                rc = pkg["root_cause"]["suspect_id"] if pkg["root_cause"] else "-"
                joint = pkg["confidence"].get("joint_with") or []
                u = pkg["usage"]
                lines.append(
                    f"| {inc} | {' + '.join([rc, *joint])} | {pkg['confidence']['level']} | "
                    f"{'yes' if rows.get(inc, {}).get('correct') else 'no'} | {'yes' if inc in falls else 'no'} | "
                    f"{u['tokens_in'] + u['tokens_out']} | [report]({name}/{version}/{inc}/report.html) |"
                )
            lines.append("")
    out_root.mkdir(parents=True, exist_ok=True)
    (out_root / "INDEX.md").write_text("\n".join(lines))
    return out_root / "INDEX.md"


if __name__ == "__main__":
    import sys

    print(export_llm() if "--llm" in sys.argv else export())
