"""The human gate: a person approves, rejects or sends back one package.

The agent never imports this module (tests/test_human_gate.py checks it), so it cannot decide about its own work.
A decision is written to review.json next to the package. The package itself is never edited, and an approval applies
nothing: it only records that a named person agreed to exactly this package. If the package changes afterwards, the
approval no longer counts.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alibi.agent import Options, Run
from alibi.gateway import SourceAdapter
from alibi.report.build import write_outputs
from alibi.report.package import Package, ReviewRequest
from alibi.timeutil import iso

DECISIONS = ("approve", "reject", "request_more_investigation")
REVIEW_FILE = "review.json"
SEEN_FILES = ("report.html", "proposed_fix.patch", "rollback.patch")  # what a person reads or uses besides the package
MAX_WIDER = 6  # doublings of the window, enough for more than a month
_REVISION = re.compile(r"revision-(\d+)")


class ReviewError(ValueError):
    """The decision was not recorded. The message says what is missing."""


def load_package(out_dir: Path) -> dict[str, Any]:
    path = Path(out_dir) / "package.json"
    if not path.is_file():
        raise ReviewError(f"no package.json in {out_dir}")
    return json.loads(path.read_text(encoding="utf-8"))


def package_digest(out_dir: Path) -> str:
    return hashlib.sha256((Path(out_dir) / "package.json").read_bytes()).hexdigest()


def _files_digest(out_dir: Path) -> dict[str, str | None]:
    """The report and the patches that go with a package. A missing one is noted as missing."""
    paths = {name: Path(out_dir) / name for name in SEEN_FILES}
    return {n: hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None for n, p in paths.items()}


def _family(out_dir: Path) -> tuple[Path, int]:
    """(folder of the first package, number of this one). Later packages sit next to each other in the first folder."""
    here = Path(out_dir).resolve()
    m = _REVISION.fullmatch(here.name)
    if m and (here.parent / "package.json").is_file():
        return here.parent, int(m.group(1))
    return here, 1


def _answers_to(out_dir: Path, first: Path) -> list[int]:
    """Numbers of the later packages that go back to this one. Folders left from an earlier run don't: they answer
    a package that is no longer there."""
    line, found = {package_digest(out_dir)}, []
    for n in sorted(int(m.group(1)) for p in first.iterdir() if (m := _REVISION.fullmatch(p.name))):
        folder = first / f"revision-{n}"
        if (folder / "package.json").is_file():
            asked = load_package(folder).get("review_request") or {}
            if asked.get("previous_package_sha256") in line:
                line.add(package_digest(folder))
                found.append(n)
    return found


def newer_package(out_dir: Path) -> Path | None:
    """The newest investigation that a person asked for after this package, if there is one."""
    first, _ = _family(out_dir)
    later = _answers_to(out_dir, first)
    return first / f"revision-{later[-1]}" if later else None


def record(out_dir: Path, decision: str, by: str, note: str = "") -> dict[str, Any]:
    """Write a person's decision. Raises ReviewError if the decision is not complete enough to stand."""
    by, note = by.strip()[:80], note.strip()[:1000]
    if decision not in DECISIONS:
        raise ReviewError(f"decision must be one of {', '.join(DECISIONS)}")
    if not by:
        raise ReviewError("enter the reviewer's name")
    rec = load_package(out_dir)["recommendation"]
    if decision == "reject" and not note:
        raise ReviewError("say why you reject it")
    if decision == "request_more_investigation" and not note:
        raise ReviewError("say what should be looked at")
    if decision == "approve" and rec["risk_level"]["level"] == "HIGH" and not note:
        raise ReviewError("the risk is HIGH, so say why you accept it")
    if decision == "approve" and (newer := newer_package(out_dir)) is not None:
        raise ReviewError(f"this package was sent back and {newer.name} replaced it, so decide on {newer}")
    earlier = current(out_dir)
    review = {
        "decision": decision,
        "decided_by": by,
        "note": note,
        "decided_at": iso(datetime.now(UTC)),
        "package_sha256": package_digest(out_dir),
        "files_sha256": _files_digest(out_dir),
        "recommendation": rec["headline"],
        "risk_level": rec["risk_level"]["level"],
        "applied": False,
        "earlier_decisions": [*earlier.pop("earlier_decisions", []), earlier] if earlier else [],
    }
    text = json.dumps(review, indent=2, ensure_ascii=False) + "\n"
    (Path(out_dir) / REVIEW_FILE).write_text(text, encoding="utf-8")
    return review


def current(out_dir: Path) -> dict[str, Any] | None:
    path = Path(out_dir) / REVIEW_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def status(out_dir: Path) -> tuple[str, str]:
    """(state, one sentence). A decision only counts for the exact package that the person saw."""
    review = current(out_dir)
    if review is None:
        return "awaiting_review", "Waiting for a person to approve, reject or send back. Nothing has been applied."
    who = f"{review['decided_by']} at {review['decided_at']}"
    if review["package_sha256"] != package_digest(out_dir):
        return "awaiting_review", f"The package changed after the decision by {who}, so that decision no longer counts."
    seen, now = review.get("files_sha256") or {}, _files_digest(out_dir)
    changed = sorted(n for n in {*seen, *now} if seen.get(n) != now.get(n))
    if changed:
        return "awaiting_review", f"{', '.join(changed)} changed after the decision by {who}, so that decision no longer counts."
    text = {
        "approve": f"Approved by {who}. Alibi applied nothing: a person makes the change through the normal release.",
        "reject": f"Rejected by {who}: {review['note']}",
        "request_more_investigation": f"Sent back by {who}: {review['note']}",
    }
    return review["decision"], text[review["decision"]]


def reinvestigate(out_dir: Path, bundle: Path | SourceAdapter, opts: Options, by: str, question: str) -> tuple[Run, Path]:
    """Investigate again after a person sent the package back, looking twice as far into the past.

    The question chooses what gets an explicit answer. It cannot change the confidence rules, the budget or the tools.
    """
    out_dir = Path(out_dir)
    previous = load_package(out_dir)
    asked_before = (previous["review_request"] or {"revision": 1})["revision"]
    first, number = _family(out_dir)
    revision = (
        max([asked_before, number, *_answers_to(first, first), *_answers_to(out_dir, first)]) + 1
    )  # an earlier answer is never written over
    cause = previous["root_cause"]["suspect_id"] if previous["root_cause"] else "no named cause"
    wider = opts.config.investigate.lookback_hours * 2 ** min(asked_before, MAX_WIDER)
    config = opts.config.model_copy(update={"investigate": opts.config.investigate.model_copy(update={"lookback_hours": wider})})
    run = Run(bundle, replace(opts, config=config))
    run.review_request = ReviewRequest(
        revision=revision,
        previous_package_sha256=package_digest(out_dir),
        previous_result=f"{cause}, {previous['confidence']['level']}, {previous['recommendation']['decision']}",
        previous_bundle_digest=previous["reproducibility"]["bundle_digest"],
        previous_suspects=[s["id"] for s in previous["suspects"]],
        asked_by=by.strip()[:80],
        question=question.strip()[:1000],
        answers=[],
    )
    return run, first / f"revision-{revision}"


def send_back(out_dir: Path, bundle: Path | SourceAdapter, opts: Options, by: str, question: str) -> tuple[Package, Path]:
    """Record the request, run the new investigation and write it next to the first one."""
    record(out_dir, "request_more_investigation", by, question)
    run, new_dir = reinvestigate(out_dir, bundle, opts, by, question)
    run.execute()
    return write_outputs(run, new_dir), new_dir
