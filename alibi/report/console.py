"""The one-screen summary for the terminal, made from the package only: what broke, why, what to change, how sure."""

from __future__ import annotations

import textwrap
from typing import Any

WIDTH = 100
LABEL = 15
DECISIONS = {
    "make_change": "Make a change",
    "confirm_first": "Confirm the cause first",
    "wait": "Wait for someone else's fix",
    "escalate": "Hand over to the owner",
    "no_change": "Change nothing",
    "investigate_more": "Collect more evidence",
}


def _row(label: str, text: str) -> str:
    lines = textwrap.wrap(text, WIDTH - LABEL, break_long_words=False, break_on_hyphens=False) or [""]
    return "\n".join([f"{label:<{LABEL}}{lines[0]}", *(" " * LABEL + x for x in lines[1:])])


def _list(label: str, items: list[str]) -> list[str]:
    return [_row(label if i == 0 else "", f"- {x}") for i, x in enumerate(items)]


def _cleared(p: dict[str, Any]) -> list[dict[str, Any]]:
    """The other suspects, loudest first: the ones a person would have blamed."""
    others = [s for s in p["suspects"] if s["status"] in ("rejected", "contributor") and s["source"] != "data_shift"]
    return sorted((s for s in others if s["id"] not in p["confidence"]["joint_with"]), key=lambda s: -s["loudness"])


def summary(p: dict[str, Any], gate: str) -> str:
    """``gate`` is the state of the human decision, which the package itself never holds."""
    rec, root = p["recommendation"], p["root_cause"]
    out = [f"{p['incident']['id']}: {p['symptom']['text'] or p['verdict_reason']}", "-" * WIDTH]
    if p.get("in_short"):
        out += [textwrap.fill(p["in_short"], WIDTH, break_long_words=False, break_on_hyphens=False), ""]
    if p["review_request"]:
        out.append(_row("You asked", p["review_request"]["question"]))
        out += _list("Answer", [f"{a['subject']}: {a['answer']}" for a in p["review_request"]["answers"]])
        out.append("")
    if root:
        out.append(_row("What broke", f"{root['suspect_id']}: {root['summary']}"))
        out.append(_row("Why", root["why"].split(" Confidence rule:")[0]))
    else:
        out.append(_row("Verdict", f"{p['verdict'].replace('_', ' ')}: {p['verdict_reason']}"))
    out.append(_row("Confidence", f"{p['confidence']['level']}: {p['confidence']['rule']}"))
    out += [_row("Not the cause", f"{s['id']}: {s['reason']}") for s in _cleared(p)[:2]]
    out.append(_row("Recommended", f"{DECISIONS[rec['decision']]}. {rec['headline']}"))
    for a in rec["actions"]:
        if a["patch"]:
            shown = [x for x in a["patch"].splitlines() if x[:1] in "+-" and x[:3] not in ("+++", "---")]
            out += [" " * LABEL + x for x in shown[:8]]
            if len(shown) > 8:
                out.append(" " * LABEL + f"... {len(shown) - 8} more lines in proposed_fix.patch")
    out.append(_row("Risk", f"{rec['risk_level']['level']}: {'; '.join(rec['risk_level']['factors'])}"))
    if rec["actions"]:
        out.append(_row("Impact", rec["impact"]["summary"]))
        out += _list(
            "Check after", [f"{v['check']}: {v['pass_if']}" for v in rec["validation"] if v["when"] == "after the change"][:2]
        )
        out.append(
            _row("Roll back", "; ".join(rec["rollback"]["steps"]) if rec["rollback"]["needed"] else rec["rollback"]["returns_to"])
        )
    else:
        out += _list("Next", [s["text"] for s in rec["next_steps"][:4]])
    out += ["-" * WIDTH, _row("HUMAN GATE", gate)]
    return "\n".join(out)
