"""Prompts live in versioned files under prompts/. Their hashes go into every report."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from alibi.config import PROMPT_DIR


@dataclass(frozen=True)
class Prompt:
    id: str
    system: str
    user_template: str
    digest: str

    def render(self, **values: str) -> str:
        text = self.user_template
        for k, v in values.items():
            text = text.replace("{{" + k + "}}", v)
        return text


def load_prompt(prompt_id: str, directory: Path = PROMPT_DIR) -> Prompt:
    path = directory / f"{prompt_id}.md"
    raw = path.read_text(encoding="utf-8")
    system, _, user = raw.partition("\n---USER---\n")
    return Prompt(prompt_id, system.strip(), user.strip(), hashlib.sha256(raw.encode()).hexdigest()[:12])


def prompt_hashes(directory: Path = PROMPT_DIR) -> dict[str, str]:
    return {p.stem: hashlib.sha256(p.read_bytes()).hexdigest()[:12] for p in sorted(directory.glob("*.md"))}
