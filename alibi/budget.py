"""Hard limits on time, tool calls, tokens and loops. Limits come from agent config only."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from alibi.config import BudgetConfig

HARD_CEILING_SECONDS = 900.0  # rule 8: held here too, for a config built without validation


class BudgetExceeded(Exception):
    def __init__(self, limit: str) -> None:
        super().__init__(f"budget limit reached: {limit}")
        self.limit = limit


@dataclass
class Budget:
    config: BudgetConfig
    started: float = field(default_factory=time.monotonic)
    tool_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    loops: int = 0
    exhausted: list[str] = field(default_factory=list)

    @property
    def wall_limit(self) -> float:
        # The ceiling goes first: min() then keeps it when a configured value is not a number.
        return min(HARD_CEILING_SECONDS, self.config.hard_ceiling_seconds, self.config.wall_clock_seconds)

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def remaining_seconds(self) -> float:
        return max(0.0, self.wall_limit - self.elapsed())

    def remaining_for_llm(self) -> float:
        """Time a model call may use. The reserve keeps a slow model from starving replay and the report."""
        reserve = min(self.config.llm_reserve_seconds, self.wall_limit / 4)
        return max(0.0, self.remaining_seconds() - reserve)

    def check_time(self) -> None:
        if self.elapsed() >= self.wall_limit:
            self._hit("wall_clock")

    def charge_tool(self) -> None:
        self.check_time()
        if self.tool_calls >= self.config.max_tool_calls:
            self._hit("tool_calls")
        self.tool_calls += 1

    def charge_tokens(self, tokens_in: int, tokens_out: int) -> None:
        self.tokens_in += tokens_in
        self.tokens_out += tokens_out
        if self.tokens_in + self.tokens_out > self.config.max_tokens:
            self._hit("tokens")

    def can_spend_tokens(self, estimate: int) -> bool:
        return self.tokens_in + self.tokens_out + estimate <= self.config.max_tokens

    def _hit(self, limit: str) -> None:
        if limit not in self.exhausted:
            self.exhausted.append(limit)
        raise BudgetExceeded(limit)
