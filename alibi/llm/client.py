"""Calls a provider, validates the reply against a schema, retries a limited number of times, then gives up
cleanly (returns None) so the caller can fall back to the reduced, code-only path."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from alibi.budget import Budget, BudgetExceeded
from alibi.config import LLMConfig
from alibi.llm.prompts import load_prompt
from alibi.llm.provider import Provider, ProviderUnavailable, QuotaExhausted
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
    failures: int = 0  # asks that ended without a valid reply, so the caller fell back to the code-only path
    truncated: int = 0
    reasoning_tokens: int = 0
    quota_exhausted: bool = False

    def ask(self, prompt_id: str, schema: type[T], stage: str, **values: str) -> T | None:
        prompt = load_prompt(prompt_id)
        user = prompt.render(**values)
        estimate = (len(prompt.system) + len(user)) // 4 + self.cfg.max_output_tokens
        if not self.budget.can_spend_tokens(estimate):
            self.failures += 1
            self.trace.step(stage, "llm_skipped", "token budget would be exceeded", prompt=prompt_id, estimate=estimate)
            return None
        if self.quota_exhausted:
            self.failures += 1
            self.trace.step(stage, "llm_skipped", "provider quota exhausted earlier in this run", prompt=prompt_id)
            return None
        problem = ""
        max_tokens = self.cfg.max_output_tokens
        for attempt in range(1, self.cfg.max_retries + 2):
            text = user if not problem else f"{user}\n\nYour previous reply was rejected: {problem}. Reply with valid JSON only."
            self.budget.check_time()
            left = self.budget.remaining_for_llm()
            if left < 1.0:
                self.failures += 1
                self.trace.step(stage, "llm_skipped", "remaining time is reserved for replay and the report", prompt=prompt_id)
                return None
            if hasattr(self.provider, "timeout"):  # an HTTP call (and its backoff) may not use the reserved time
                self.provider.timeout = min(120.0, left)
                self.provider.deadline = time.monotonic() + left
            try:
                out = self.provider.complete(prompt_id, prompt.system, text, max_tokens, self.cfg.temperature)
            except QuotaExhausted as exc:
                self.quota_exhausted = True
                self.failures += 1
                self.trace.step(stage, "llm_error", str(exc), prompt=prompt_id, attempt=attempt, quota=True)
                return None
            except ProviderUnavailable as exc:
                self.failures += 1
                self.trace.step(stage, "llm_error", str(exc), prompt=prompt_id, attempt=attempt)
                return None
            self.calls += 1
            self.reasoning_tokens += out.reasoning_tokens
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
            if out.truncated:
                # Thinking tokens can use up the output limit and cut the JSON off: retry once with more room.
                self.truncated += 1
                problem = "the reply was cut off at the output limit; answer more briefly"
                self.trace.step(
                    stage,
                    "llm_truncated",
                    problem,
                    prompt=prompt_id,
                    attempt=attempt,
                    max_tokens=max_tokens,
                    tokens_in=out.tokens_in,
                    tokens_out=out.tokens_out,
                )
                max_tokens = self.cfg.max_output_tokens + self.cfg.truncation_headroom
                continue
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
        self.failures += 1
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
