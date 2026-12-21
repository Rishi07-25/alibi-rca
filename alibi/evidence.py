"""Evidence store: everything the agent retrieved, under stable IDs.

IDs look like ``logs/parser.log#L42``, ``logs/parser.log#L40-L44`` (line ranges of a file that was read)
or ``changes.json#r3`` (the fourth record of a structured file). Derived facts computed by code,
such as a metric baseline, get IDs under the ``derived:`` prefix and carry the IDs they were computed from.
Only text that passed through the gateway (and so was masked) can enter the store.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_LINE_ID = re.compile(r"^(?P<path>.+)#L(?P<a>\d+)(?:-L(?P<b>\d+))?$")
_WS = re.compile(r"\s+")


@dataclass(frozen=True)
class EvidenceItem:
    id: str
    source: str
    kind: str
    text: str
    line_start: int | None = None
    line_end: int | None = None
    derived_from: tuple[str, ...] = ()


@dataclass
class EvidenceStore:
    files: dict[str, list[str]] = field(default_factory=dict)
    items: dict[str, EvidenceItem] = field(default_factory=dict)

    def register_file(self, relpath: str, masked_text: str) -> None:
        self.files[relpath] = masked_text.splitlines()

    def add(self, item: EvidenceItem) -> str:
        self.items.setdefault(item.id, item)
        return item.id

    def line_id(self, relpath: str, start: int, end: int | None = None) -> str:
        if end is None or end == start:
            return f"{relpath}#L{start}"
        return f"{relpath}#L{start}-L{end}"

    def derived(self, key: str, text: str, derived_from: list[str]) -> str:
        return self.add(EvidenceItem(f"derived:{key}", "derived", "derived", text, derived_from=tuple(derived_from)))

    def resolve(self, evidence_id: str) -> EvidenceItem | None:
        if evidence_id in self.items:
            return self.items[evidence_id]
        m = _LINE_ID.match(evidence_id)
        if not m or m.group("path") not in self.files:
            return None
        lines = self.files[m.group("path")]
        a = int(m.group("a"))
        b = int(m.group("b") or a)
        if a < 1 or b < a or b > len(lines):
            return None
        return EvidenceItem(evidence_id, m.group("path"), "lines", "\n".join(lines[a - 1 : b]), a, b)

    def exists(self, evidence_id: str) -> bool:
        return self.resolve(evidence_id) is not None

    def contains_quote(self, evidence_id: str, quote: str) -> bool:
        item = self.resolve(evidence_id)
        if item is None:
            return False
        haystack = _norm(item.text)
        if _norm(quote) in haystack:
            return True
        return any(_norm(quote) in _norm(self.resolve(d).text) for d in item.derived_from if self.resolve(d))

    def context(self, evidence_id: str, radius: int = 3) -> tuple[int, list[str]] | None:
        """Source lines around an item, for the report's 'open to source' view."""
        item = self.resolve(evidence_id)
        if item is None or item.line_start is None or item.source not in self.files:
            return None
        lines = self.files[item.source]
        a = max(1, item.line_start - radius)
        b = min(len(lines), (item.line_end or item.line_start) + radius)
        return a, lines[a - 1 : b]


def _norm(text: str) -> str:
    return _WS.sub(" ", text).strip().lower()
