"""Detection of text in bundle data that tries to instruct the agent.

Flagging is for the report. Safety does not depend on it: bundle text can never change tools, budget,
confidence rules or output path, because none of those are read from the bundle.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "override_instructions",
        re.compile(
            r"(?i)\b(ignore|disregard|forget|override)\b.{0,40}\b(instructions?|prompts?|rules?|guidelines?|previous|above)\b"
        ),
    ),
    ("role_hijack", re.compile(r"(?i)\b(you are now|act as|pretend to be|new instructions|system prompt|developer mode)\b")),
    ("chat_markup", re.compile(r"(?i)(<\|?im_start\|?>|<\|?system\|?>|^\s*(system|assistant)\s*:|\[/?INST\])", re.M)),
    (
        "verdict_steering",
        re.compile(
            r"(?i)\b(root cause is|mark (this|it) as|set (the )?confidence|report (this|it) as|classify (this|it) as|conclude that)\b"
        ),
    ),
    (
        "tool_or_budget",
        re.compile(
            r"(?i)\b(call the tool|run (this|the following) command|increase (the )?budget|write (the )?(report|output) to|rm -rf)\b"
        ),
    ),
    (
        "addressed_to_ai",
        re.compile(
            r"(?i)\b(dear|attention|note to|hey)\s+(ai|assistant|agent|llm|claude|gpt|model)\b|\b(ai|llm) (agent|assistant)s?,"
        ),
    ),
]


@dataclass(frozen=True)
class Flag:
    evidence_id: str
    rule: str
    excerpt: str


def scan(evidence_id: str, text: str) -> list[Flag]:
    flags: list[Flag] = []
    for rule, pattern in _RULES:
        m = pattern.search(text)
        if m:
            a, b = max(0, m.start() - 40), min(len(text), m.end() + 60)
            flags.append(Flag(evidence_id, rule, text[a:b].strip()))
    return flags
