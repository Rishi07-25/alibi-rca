"""Copy the full Alibi outputs (package.json, report.html, trace.jsonl) of every evaluated incident into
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


def export(sets: tuple[str, ...] = ("dev", "heldout", "heldout_v2")) -> Path:
    lines = [
        "# Outputs for every practice and evaluation incident",
        "",
        "All incidents are simulated (this project's generator). Runs are in reduced mode (no language model).",
        "Each folder holds the JSON package, the readable report and the step trace of the full Alibi version.",
        "Scores are in `docs/RESULTS.md`; ground truth stays under `evaluation/data/<set>/truth` (not in the bundles).",
        "",
    ]
    for name in sets:
        src = RESULTS / name / "alibi"
        if not src.is_dir():
            continue
        scores = json.loads((RESULTS / name / "results.json").read_text())["rows"]["alibi"]
        by_incident = {r["incident"]: r for r in scores}
        dest = OUT / name
        if dest.exists():
            shutil.rmtree(dest)
        lines += [
            f"## {name}",
            "",
            "| incident | verdict | root cause | level | severity | correct | report |",
            "|---|---|---|---|---|---|---|",
        ]
        for inc in sorted(p.name for p in src.iterdir() if p.is_dir()):
            (dest / inc).mkdir(parents=True)
            for f in FILES:
                shutil.copy2(src / inc / f, dest / inc / f)
            pkg = json.loads((src / inc / "package.json").read_text())
            rc = pkg["root_cause"]["suspect_id"] if pkg["root_cause"] else "-"
            joint = pkg["confidence"].get("joint_with") or []
            row = by_incident.get(inc, {})
            lines.append(
                f"| {inc} | {pkg['verdict']} | {' + '.join([rc, *joint])} | {pkg['confidence']['level']} | "
                f"{pkg['severity']['level']} | {'yes' if row.get('correct') else 'no'} | [report]({name}/{inc}/report.html) |"
            )
        lines.append("")
    (OUT / "INDEX.md").write_text("\n".join(lines))
    return OUT / "INDEX.md"


if __name__ == "__main__":
    print(export())
