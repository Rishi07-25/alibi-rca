"""Run Alibi on the incidents in real tool formats and score them. Usage: python -m evaluation.tool_formats.run [--out DIR]

A cause counts as right when the named root cause, or the evidence it cites, contains the text that identifies the true
cause (a commit, a change number, an error). ``high_confidence_wrong`` means PROVEN or SUPPORTED with a wrong cause.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config
from alibi.report.package import Package

HERE = Path(__file__).resolve().parent


def check_frozen(root: Path = HERE) -> str:
    """The digest of the set. It has to match FROZEN.json, so nobody can edit an incident or an answer unnoticed."""
    digest = hashlib.sha256()
    for sub in ("bundles", "truth"):
        for path in sorted(p for p in (root / sub).rglob("*") if p.is_file()):
            digest.update(f"{path.relative_to(root).as_posix()}\n".encode() + path.read_bytes())
    return digest.hexdigest()


def score(package: Package, truth: dict) -> dict[str, object]:
    rc = package.root_cause
    texts = {e.id: e.text for e in package.evidence}
    said = " ".join([rc.suspect_id, rc.summary, *(texts.get(i, "") for i in rc.evidence_ids)]) if rc else ""
    if truth["verdict"] == "incident":
        right = package.verdict == "incident" and any(token in said for token in truth["cause"])
    elif truth["verdict"] == "false_alarm":
        right = package.verdict == "false_alarm"
    else:
        right = rc is None and package.verdict != "false_alarm"
    level = package.confidence.level
    return {
        "incident": truth["incident"],
        "class": truth["class"],
        "right": right,
        "verdict": package.verdict,
        "root_cause": rc.suspect_id if rc else None,
        "level": level,
        "high_confidence_wrong": not right and level in ("PROVEN", "SUPPORTED"),
        "seconds": round(package.usage.elapsed_seconds, 2) if hasattr(package.usage, "elapsed_seconds") else None,
        "tokens": getattr(package.usage, "total_tokens", None),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=None, help="keep the packages here")
    args = ap.parse_args()
    out = args.out or Path(tempfile.mkdtemp())
    frozen = json.loads((HERE / "FROZEN.json").read_text())
    if check_frozen() != frozen["sha256"]:
        raise SystemExit("the set does not match FROZEN.json")
    rows = []
    for path in sorted((HERE / "truth").glob("*.json")):
        truth = json.loads(path.read_text())
        name = truth["incident"]
        rows.append(score(investigate(HERE / "bundles" / name, out / name, Options(config=load_config())), truth))
        r = rows[-1]
        print(f"{'right' if r['right'] else 'WRONG':6} {name:26} {r['verdict']:18} {r['level']:14} {r['root_cause']}")
    wrong = sum(bool(r["high_confidence_wrong"]) for r in rows)
    print(f"{sum(bool(r['right']) for r in rows)}/{len(rows)} right, {wrong} wrong at high confidence")
    (out / "results.json").write_text(json.dumps({"set_sha256": frozen["sha256"], "rows": rows}, indent=1) + "\n")


if __name__ == "__main__":
    main()
