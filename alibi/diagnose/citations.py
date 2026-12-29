"""Citation checker. Every claim must cite evidence that was actually retrieved, and every quote must appear
verbatim (ignoring case and whitespace) in the item it cites. Claims that fail are removed."""

from __future__ import annotations

from dataclasses import dataclass, field

from alibi.evidence import EvidenceStore


@dataclass
class Claim:
    role: str  # root_cause | chain | rejection | context
    text: str
    evidence_ids: list[str]
    quotes: list[tuple[str, str]] = field(default_factory=list)  # (evidence_id, quoted text)
    ref: str | None = None  # suspect id this claim is about, if any


@dataclass
class CheckedClaims:
    kept: list[Claim]
    removed: list[tuple[Claim, str]]

    @property
    def root_cause_ok(self) -> bool:
        """One failing claim about the root cause is enough to name no cause."""
        return not any(c.role == "root_cause" for c, _ in self.removed)


def check_claims(claims: list[Claim], store: EvidenceStore) -> CheckedClaims:
    kept: list[Claim] = []
    removed: list[tuple[Claim, str]] = []
    for c in claims:
        problem = _problem(c, store)
        if problem:
            removed.append((c, problem))
        else:
            kept.append(c)
    return CheckedClaims(kept, removed)


def _problem(c: Claim, store: EvidenceStore) -> str | None:
    if not c.evidence_ids:
        return "cites no evidence"
    unknown = [e for e in c.evidence_ids if not store.exists(e)]
    if unknown:
        return f"cites evidence that was never retrieved: {', '.join(unknown[:3])}"
    for eid, quote in c.quotes:
        if eid not in c.evidence_ids:
            return f"quotes {eid} without citing it"
        if not store.contains_quote(eid, quote):
            return f"quoted text not found in {eid}: {quote[:60]!r}"
    return None
