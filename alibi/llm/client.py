"""Calls a provider, validates the reply against a schema, retries a limited number of times, then gives up
cleanly (returns None) so the caller can fall back to the reduced, code-only path."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from alibi.budget import Budget, BudgetExceeded
from alibi.config import LLMConfig
from alibi.llm.prompts import load_prompt
from alibi.llm.provider import Provider, ProviderUnavailable
from alibi.trace import Trace

T = TypeVar("T", bound=BaseModel)
_JSON = re.compile(r"\{.*\}", re.S)


@dataclass
class LLMClient:
    provider: Provider
    cfg: LLMConfig
    budget: Budget
    trace: Trace
    calls: int = 0

    def ask(self, prompt_id: str, schema: type[T], stage: str, **values: str) -> T | None:
        prompt = load_prompt(prompt_id)
        user = prompt.render(**values)
        estimate = (len(prompt.system) + len(user)) // 4 + self.cfg.max_output_tokens
        if not self.budget.can_spend_tokens(estimate):
            self.trace.step(stage, "llm_skipped", "token budget would be exceeded", prompt=prompt_id, estimate=estimate)
            return None
        problem = ""
        for attempt in range(1, self.cfg.max_retries + 2):
            text = user if not problem else f"{user}\n\nYour previous reply was rejected: {problem}. Reply with valid JSON only."
            self.budget.check_time()
            if hasattr(self.provider, "timeout"):  # an HTTP call may not outlive the time budget
                self.provider.timeout = max(1.0, min(120.0, self.budget.remaining_seconds()))
            try:
                out = self.provider.complete(prompt_id, prompt.system, text, self.cfg.max_output_tokens, self.cfg.temperature)
            except ProviderUnavailable as exc:
                self.trace.step(stage, "llm_error", str(exc), prompt=prompt_id, attempt=attempt)
                return None
            self.calls += 1
            try:
                self.budget.charge_tokens(out.tokens_in, out.tokens_out)
            except BudgetExceeded:
                self.trace.step(
                    stage,
                    "llm_call",
                    "token budget reached",
                    prompt=prompt_id,
                    tokens_in=out.tokens_in,
                    tokens_out=out.tokens_out,
                )
                raise
            try:
                parsed = schema.model_validate(json.loads(_extract(out.text)))
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                problem = str(exc).splitlines()[0][:200]
                self.trace.step(
                    stage,
                    "llm_invalid",
                    problem,
                    prompt=prompt_id,
                    attempt=attempt,
                    tokens_in=out.tokens_in,
                    tokens_out=out.tokens_out,
                )
                continue
            self.trace.step(
                stage,
                "llm_call",
                "valid reply",
                prompt=prompt_id,
                prompt_hash=prompt.digest,
                attempt=attempt,
                tokens_in=out.tokens_in,
                tokens_out=out.tokens_out,
                model=out.model,
            )
            return parsed
        self.trace.step(stage, "llm_gave_up", f"no valid reply after {self.cfg.max_retries + 1} attempts", prompt=prompt_id)
        return None


def _extract(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("{"):
        return stripped
    m = _JSON.search(stripped)
    if not m:
        raise ValueError("no JSON object in reply")
    return m.group(0)
