"""The one small interface every model sits behind, plus provider construction from agent config."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from alibi.config import LLMConfig


@dataclass(frozen=True)
class Completion:
    text: str
    tokens_in: int
    tokens_out: int
    model: str


class Provider(Protocol):
    name: str
    model: str

    def complete(self, prompt_id: str, system: str, user: str, max_tokens: int, temperature: float) -> Completion: ...


class ProviderUnavailable(Exception):
    pass


def make_provider(cfg: LLMConfig) -> Provider | None:
    """None means --no-llm (reduced mode). Real providers need a key in the environment / .env."""
    if cfg.provider in ("none", "", None):
        return None
    if cfg.provider == "fake":
        from alibi.llm.fake import FakeProvider

        return FakeProvider()
    from alibi.llm.http_providers import AnthropicProvider, OpenAICompatibleProvider

    if not cfg.model:
        raise ProviderUnavailable(f"llm.model must be set for provider {cfg.provider!r}")
    if cfg.provider == "anthropic":
        return AnthropicProvider(cfg.model)
    if cfg.provider == "openai_compatible":
        return OpenAICompatibleProvider(cfg.model)
    raise ProviderUnavailable(f"unknown llm provider {cfg.provider!r}")
