"""Answer a reviewer's question from the evidence, by code.

The question picks suspects and search terms. It is typed by a person, but it still has no say in the confidence rules.
What the evidence does not cover is said, not guessed.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING

from alibi.investigate.lineage import norm
from alibi.investigate.suspects import Suspect
from alibi.report.package import ReviewerAnswer

if TYPE_CHECKING:
    from alibi.agent import Run

_COMMON = set(
    "what about could that this thi with from have been were when where which would should there their they then than cause caused "
    "because problem issue incident change changed check look please again more also only just into over after before still "
    "really sure think other wrong right metric alert value evidence figure number time date hour reason root please maybe why".split()
)
MAX_SUSPECTS = 4
MAX_TERMS = 4
MAX_HITS = 30
_NAME_LIKE = re.compile(r"[A-Za-z][\w.\-/]*[\d_\-./][\w.\-/]*\w|\d[\w\-]*[a-z][\w\-]*")
_QUOTED = re.compile(r"[\"“']([^\"”']{3,80})[\"”']")


def answer(run: Run) -> list[ReviewerAnswer]:
    req = run.review_request
    assert req is not None
    out = [_compared(run)]
    asked = _asked_about(run, req.question)
    out += [_about(run, s) for s in asked[:MAX_SUSPECTS]]
    known = {norm(x) for s in asked for x in (s.id, s.component or "")}
    terms = [t for t in dict.fromkeys(_QUOTED.findall(req.question) + _NAME_LIKE.findall(req.question)) if norm(t) not in known]
    out += [_searched(run, t) for t in terms[:MAX_TERMS]]
    if len(out) == 1:
        text = "The question names no suspect, component or file that is in the evidence, so only the wider search was done."
        out.append(ReviewerAnswer(subject="Your question", answer=text, evidence_ids=[]))
    return out


def _asked_about(run: Run, question: str) -> list[Suspect]:
    text = question.lower()

    def named(name: str | None) -> bool:
        return bool(name) and re.search(rf"(?<![\w]){re.escape(name.lower())}(?![\w])", text) is not None  # type: ignore[union-attr]

    ranked = run.ranked()
    by_name = sorted((s for s in ranked if named(s.id) or named(s.component)), key=lambda s: not named(s.id))
    return by_name or _described(ranked, question)


def _described(ranked: list[Suspect], question: str) -> list[Suspect]:
    """Suspects that share the question's ordinary words, such as "the batch window", when it names none of them."""
    asked = _words(question)
    said = {s.id: asked & _words(f"{s.id} {s.component or ''} {s.summary}") for s in ranked}
    counts = Counter(w for words in said.values() for w in words)
    # one word is only enough when it points at a single suspect
    fits = {i: len(words) for i, words in said.items() if len(words) >= 2 or any(counts[w] == 1 for w in words)}
    best = max(fits.values(), default=0)
    return [s for s in ranked if fits.get(s.id) == best] if best else []


def _words(text: str) -> set[str]:
    words = (w.rstrip("s") for part in norm(text).split("_") for w in re.findall(r"[a-z]{4,}", part))
    return {w for w in words if w not in _COMMON}


def _compared(run: Run) -> ReviewerAnswer:
    req = run.review_request
    assert req and run.recommendation
    now = f"{run.leader.id if run.leader else 'no named cause'}, {run.confidence.level}, {run.recommendation.decision}"
    new = [s.id for s in run.suspects if s.id not in req.previous_suspects]
    same_evidence = run.reproducibility()["bundle_digest"] == req.previous_bundle_digest
    parts = [f"Looked {run.lookback_hours} h back this time."]
    parts.append(f"New suspects: {', '.join(new[:5])}." if new else "That opened no new suspect.")
    parts.append(
        f"The result is the same: {now}." if now == req.previous_result else f"It was {req.previous_result}. It is now {now}."
    )
    if not same_evidence:
        parts.append("The evidence itself has changed since the last package.")
    return ReviewerAnswer(subject="Compared with the last package", answer=" ".join(parts), evidence_ids=[])


def _about(run: Run, s: Suspect) -> ReviewerAnswer:
    parts = []
    result = next((x for x in run.replay.per_suspect if x.suspect_id == s.id), None) if run.replay.faithful else None
    if run.leader is not None and s.id == run.leader.id:
        parts.append(f"It is the named cause ({run.confidence.level}): {run.confidence.rule}.")
    if result:
        parts.append(
            f"What if only {s.id} is undone? The metric goes from {run.replay.broken_value:.4g} to {result.undo_value:.4g}, "
            f"{result.undo_recovery:.0%} of the damage. Putting only {s.id} into a healthy pipeline recreates {result.inject_recreation:.0%} of it."
        )
    elif run.replay.faithful:
        parts.append(f"The replay material does not cover {s.id}, so undoing it could not be tried.")
    for_it = [f"{k}: {c.detail}" for k, c in s.checks.items() if c.result == "for" and c.detail]
    against = [f"{k}: {c.detail}" for k, c in s.checks.items() if c.result == "against" and c.detail]
    if for_it:
        parts.append(f"For it: {'; '.join(for_it)}.")
    if against:
        parts.append(f"Against it: {'; '.join(against)}.")
    if s.loudness:
        parts.append(f"It has {s.loudness} error lines. They are recorded, but volume is not proof.")
    ids = [run.replay.evidence_id] if result and run.replay.evidence_id else []
    return ReviewerAnswer(subject=s.id, answer=" ".join(parts), evidence_ids=[*ids, *s.all_evidence()[:3]])


def _searched(run: Run, term: str) -> ReviewerAnswer:
    assert run.gw
    ids = [str(h["evidence_id"]) for h in run.gw.search(re.escape(term), max_hits=MAX_HITS)]
    if not ids:
        return ReviewerAnswer(subject=term, answer="It does not appear anywhere in the evidence.", evidence_ids=[])
    files = list(dict.fromkeys(i.split("#")[0] for i in ids))
    text = f"It appears on {len(ids)}{' or more' if len(ids) == MAX_HITS else ''} line(s), in {', '.join(files[:4])}. It is not a suspect."
    return ReviewerAnswer(subject=term, answer=text, evidence_ids=ids[:3])
