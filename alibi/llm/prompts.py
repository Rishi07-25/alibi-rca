"""Prompts live in versioned files under prompts/. Their hashes go into every report."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from alibi.config import PROMPT_DIR

_SLOT = re.compile(r"\{\{(\w+)\}\}")
_TAG_START = re.compile(r"(?i)<(?=\s*/?\s*untrusted_data)")


def neutralise(text: str) -> str:
    """Text that is about to be wrapped as untrusted data must not be able to open or close the wrapper."""
    return _TAG_START.sub("&lt;", text)


@dataclass(frozen=True)
class Prompt:
    id: str
    system: str
    user_template: str
    digest: str

    def render(self, **values: str) -> str:
        """One pass, so a value cannot name another slot. A value that lands inside a wrapper is neutralised."""

        def fill(m: re.Match[str]) -> str:
            value = values.get(m.group(1))
            if value is None:
                return m.group(0)
            before = self.user_template[: m.start()]
            wrapped = before.rfind("<untrusted_data>") > before.rfind("</untrusted_data>")
            return neutralise(value) if wrapped else value

        return _SLOT.sub(fill, self.user_template)


def load_prompt(prompt_id: str, directory: Path = PROMPT_DIR) -> Prompt:
    path = directory / f"{prompt_id}.md"
    raw = path.read_text(encoding="utf-8")
    system, _, user = raw.partition("\n---USER---\n")
    return Prompt(prompt_id, system.strip(), user.strip(), hashlib.sha256(raw.encode()).hexdigest()[:12])


def prompt_hashes(directory: Path = PROMPT_DIR) -> dict[str, str]:
    return {p.stem: hashlib.sha256(p.read_bytes()).hexdigest()[:12] for p in sorted(directory.glob("*.md"))}
