"""Rule 8: hard limits on time, tool calls and tokens; when hit, report the best result so far."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import BudgetConfig, load_config
from alibi.llm.fake import FakeProvider


def _cfg(**budget):
    base = load_config()
    return base.model_copy(update={"budget": base.budget.model_copy(update=budget)})


def test_hard_ceiling_cannot_exceed_15_minutes() -> None:
    with pytest.raises(ValidationError):
        BudgetConfig(hard_ceiling_seconds=901)


def test_tool_call_budget_stops_and_still_reports(bundles: Path, tmp_path: Path) -> None:
    pkg = investigate(bundles / "running_example", tmp_path / "o", Options(config=_cfg(max_tool_calls=0)))
    assert "tool_calls" in pkg.budget["exhausted"]
    assert (tmp_path / "o" / "report.html").is_file()
    assert pkg.verdict == "incident"
    assert any(m["item"] == "budget" for m in pkg.missing_evidence)


def test_wall_clock_budget_stops_and_still_reports(bundles: Path, tmp_path: Path) -> None:
    pkg = investigate(bundles / "running_example", tmp_path / "o", Options(config=_cfg(wall_clock_seconds=0.0)))
    assert "wall_clock" in pkg.budget["exhausted"]
    assert (tmp_path / "o" / "package.json").is_file()


def test_token_budget_blocks_llm_calls(bundles: Path, tmp_path: Path) -> None:
    fake = FakeProvider()
    pkg = investigate(bundles / "running_example", tmp_path / "o", Options(config=_cfg(max_tokens=10), provider=fake))
    assert fake.calls == []
    assert pkg.usage["tokens_in"] == 0


def test_running_example_is_fast(run_once) -> None:
    pkg, _ = run_once("running_example")
    assert pkg.usage["wall_seconds"] < 180
