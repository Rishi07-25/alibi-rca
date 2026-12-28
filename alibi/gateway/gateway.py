"""The read-only gateway: the single path from a bundle to the rest of the agent.

It exposes list, read and search only. Everything it returns is masked first and registered in the
evidence store, and every text it serves is scanned for instructions aimed at the agent.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field

from alibi.evidence import EvidenceStore
from alibi.gateway.adapter import AccessDenied, SourceAdapter
from alibi.gateway.injection import Flag, scan
from alibi.gateway.masking import Masker

READ_ONLY_OPERATIONS = frozenset({"list_files", "read_text", "read", "search"})
MAX_READ_LINES = 400


@dataclass
class ReadOnlyGateway:
    adapter: SourceAdapter
    store: EvidenceStore = field(default_factory=EvidenceStore)
    masker: Masker = field(default_factory=Masker)
    flags: list[Flag] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    truncated: list[str] = field(default_factory=list)
    _cache: dict[str, str] = field(default_factory=dict)
    _files: list[str] | None = None

    def list_files(self) -> list[str]:
        if self._files is None:
            self._files, refused = self.adapter.list()
            self.refused.extend(refused)
        return list(self._files)

    def read_text(self, relpath: str) -> str:
        """Whole file, decoded and masked. Raises AccessDenied for paths outside the bundle."""
        if relpath in self._cache:
            return self._cache[relpath]
        if relpath not in self.list_files():
            self.adapter.read_bytes(relpath)  # raises AccessDenied / FileNotFoundError with the real reason
            raise AccessDenied(f"not a listed bundle file: {relpath}")
        raw, truncated = self.adapter.read_bytes(relpath)
        if truncated:
            self.truncated.append(relpath)
        text = raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
        lower = relpath.lower()
        if lower.endswith((".csv", ".tsv")):
            masked = self.masker.mask_csv(text, "\t" if lower.endswith(".tsv") else None)
        else:
            masked = self.masker.mask(text)
        self._cache[relpath] = masked
        self.store.register_file(relpath, masked)
        self._scan_lines(relpath, masked)
        return masked

    def read(self, relpath: str, start_line: int = 1, end_line: int | None = None) -> dict[str, object]:
        lines = self.read_text(relpath).splitlines()
        start = max(1, int(start_line))
        end = min(len(lines), int(end_line) if end_line else start + MAX_READ_LINES - 1, start + MAX_READ_LINES - 1)
        if not lines or start > len(lines):
            return {"evidence_id": None, "path": relpath, "text": "", "lines": 0}
        return {
            "evidence_id": self.store.line_id(relpath, start, end),
            "path": relpath,
            "first_line": start,
            "text": "\n".join(f"{i}: {lines[i - 1]}" for i in range(start, end + 1)),
            "lines": len(lines),
        }

    def search(self, pattern: str, path_glob: str | None = None, max_hits: int = 30) -> list[dict[str, object]]:
        try:
            rx = re.compile(pattern, re.IGNORECASE)
        except re.error:
            rx = re.compile(re.escape(pattern), re.IGNORECASE)
        hits: list[dict[str, object]] = []
        for relpath in self.list_files():
            if path_glob and not fnmatch.fnmatch(relpath, path_glob):
                continue
            for i, line in enumerate(self.read_text(relpath).splitlines(), start=1):
                if rx.search(line):
                    hits.append({"evidence_id": self.store.line_id(relpath, i), "text": line[:500]})
                    if len(hits) >= max_hits:
                        return hits
        return hits

    def _scan_lines(self, relpath: str, masked: str) -> None:
        for i, line in enumerate(masked.splitlines(), start=1):
            for flag in scan(self.store.line_id(relpath, i), line):
                self.flags.append(flag)
