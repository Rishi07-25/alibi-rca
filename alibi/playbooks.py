"""Declarative playbooks, one YAML file per failure class, discovered by globbing the playbook directory.

Adding a class means adding a file. The agent code never names a class. Playbooks describe kinds of
evidence (patterns, change kinds, tools to try); they never contain answers.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Playbook:
    id: str
    name: str
    description: str
    change_kinds: tuple[str, ...]
    patterns: tuple[re.Pattern[str], ...]
    evidence_first: tuple[dict[str, str], ...]
    tools: tuple[str, ...]
    replay_actions: tuple[str, ...]
    control: str
    fallback: bool
    digest: str
    counter_evidence: str = ""


@dataclass
class PlaybookSet:
    books: list[Playbook] = field(default_factory=list)

    @property
    def fallback(self) -> Playbook:
        return next(b for b in self.books if b.fallback)

    def get(self, pid: str | None) -> Playbook:
        return next((b for b in self.books if b.id == pid), self.fallback)

    def classify(self, kind: str, text: str) -> tuple[Playbook, str]:
        """Best playbook for a suspect of this change kind whose evidence reads ``text``."""
        best, best_score, best_why = self.fallback, 0.0, "no class matched"
        for b in self.books:
            if b.fallback:
                continue
            score, why = 0.0, []
            if kind in b.change_kinds:
                score += 2
                why.append(f"change kind {kind}")
            hits = [p.pattern for p in b.patterns if p.search(text)]
            score += min(3, len(hits))
            if hits:
                why.append(f"{len(hits)} evidence pattern(s)")
            if score > best_score:
                best, best_score, best_why = b, score, ", ".join(why)
        if best_score < 2:
            return self.fallback, f"best match scored {best_score:g} (< 2); using the generic fallback"
        return best, best_why

    def digests(self) -> dict[str, str]:
        return {b.id: b.digest for b in self.books}


def load_playbooks(directory: Path) -> PlaybookSet:
    books = []
    for path in sorted(directory.glob("*.y*ml")):
        raw = path.read_bytes()
        data = yaml.safe_load(raw) or {}
        books.append(
            Playbook(
                id=str(data["id"]),
                name=str(data.get("name", data["id"])),
                description=str(data.get("description", "")),
                change_kinds=tuple(str(k) for k in data.get("change_kinds") or ()),
                patterns=tuple(re.compile(p, re.IGNORECASE) for p in data.get("signal_patterns") or ()),
                evidence_first=tuple(dict(e) for e in data.get("evidence_first") or ()),
                tools=tuple(data.get("tools") or ()),
                replay_actions=tuple(data.get("replay_actions") or ()),
                control=str(data.get("control", "")),
                fallback=bool(data.get("fallback", False)),
                digest=hashlib.sha256(raw).hexdigest()[:12],
                counter_evidence=str(data.get("counter_evidence", "")),
            )
        )
    if not any(b.fallback for b in books):
        raise ValueError(f"no fallback playbook in {directory}")
    return PlaybookSet(books)
