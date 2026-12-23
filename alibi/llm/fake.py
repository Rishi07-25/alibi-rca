"""Deterministic fake provider for tests. Responses are scripted per prompt id; no network."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from alibi.llm.provider import Completion

Responder = Callable[[str, str], str]


@dataclass
class FakeProvider:
    name: str = "fake"
    model: str = "fake-0"
    scripts: dict[str, list[str] | Responder] = field(default_factory=dict)
    calls: list[tuple[str, str]] = field(default_factory=list)

    def complete(self, prompt_id: str, system: str, user: str, max_tokens: int, temperature: float | None) -> Completion:
        self.calls.append((prompt_id, user))
        script = self.scripts.get(prompt_id)
        if script is None:
            text = "{}"
        elif callable(script):
            text = script(system, user)
        else:
            text = script.pop(0) if len(script) > 1 else script[0]
        return Completion(text, len(system + user) // 4, len(text) // 4, self.model)
