"""Agent configuration. Loaded only from the repository or a path given on the command line, never from a bundle."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "alibi.yaml"
PLAYBOOK_DIR = REPO_ROOT / "playbooks"
PROMPT_DIR = REPO_ROOT / "prompts"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ConfidenceConfig(_Frozen):
    replay_threshold: float = Field(0.80, gt=0, le=1)
    replay_fidelity_tolerance: float = Field(0.25, ge=0, le=1)
    control_min_peers: int = Field(1, ge=1)


class DetectConfig(_Frozen):
    robust_z_threshold: float = 3.5
    min_samples: int = 8
    min_weekday_samples: int = 3
    history_days: int = 35
    group_window_minutes: int = 180


class InvestigateConfig(_Frozen):
    lookback_hours: int = 72
    burst_merge_minutes: int = 45
    max_hypotheses: int = Field(5, ge=3, le=5)


class BudgetConfig(_Frozen):
    wall_clock_seconds: float = 180
    hard_ceiling_seconds: float = Field(900, le=900)
    max_tool_calls: int = 80
    max_tokens: int = 150_000
    max_investigation_loops: int = 2
    llm_reserve_seconds: float = Field(45, ge=0)  # kept for replay and the report; model calls may not use it


class LLMConfig(_Frozen):
    provider: str = "none"
    use: Literal["always", "when_needed"] = "always"  # when_needed: only if the checks end without a named cause
    model: str | None = None
    temperature: float | None = 0.0  # None: do not send (some models reject or discourage it)
    max_output_tokens: int = 2000
    max_retries: int = 2
    reasoning_effort: str | None = None  # OpenAI-compatible providers only, e.g. "low"
    min_seconds_between_calls: float = 0.0  # pacing for free-tier requests-per-minute limits
    truncation_headroom: int = 4000  # extra output tokens for one retry when a reply is cut off at the limit


class ReplayConfig(_Frozen):
    statement_timeout_seconds: float = 20
    memory_limit: str = "512MB"
    max_pairs: int = 6
    max_compared_rows: int = 200_000  # fix rehearsal: larger tables are not compared row by row


class AlibiConfig(_Frozen):
    version: int = 1
    seed: int = 7
    confidence: ConfidenceConfig = ConfidenceConfig()
    detect: DetectConfig = DetectConfig()
    investigate: InvestigateConfig = InvestigateConfig()
    budget: BudgetConfig = BudgetConfig()
    llm: LLMConfig = LLMConfig()
    replay: ReplayConfig = ReplayConfig()

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:16]


def load_config(path: Path | None = None) -> AlibiConfig:
    data = yaml.safe_load((path or DEFAULT_CONFIG_PATH).read_text()) or {}
    return AlibiConfig.model_validate(data)
