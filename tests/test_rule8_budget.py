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


def test_replay_stops_at_the_deadline_and_never_proves(bundles, tmp_path, monkeypatch) -> None:
    import time

    import alibi.agent as agent_mod
    from alibi.replay import runner

    original = runner.run_replay
    monkeypatch.setattr(agent_mod, "run_replay", lambda *a: original(*a[:-1], time.monotonic()))
    pkg = investigate(bundles / "running_example", tmp_path / "o", Options(config=load_config()))
    assert pkg.replay.status == "failed" and "time budget" in pkg.replay.detail
    assert pkg.confidence["level"] != "PROVEN"


def test_replay_cut_short_keeps_what_it_measured(bundles, tmp_path, monkeypatch) -> None:
    from alibi.replay import runner
    from alibi.replay.sandbox import OutOfTime

    calls = {"n": 0}
    real = runner.run_metric

    def limited(*a, **k):
        calls["n"] += 1
        if calls["n"] > 4:  # broken, healthy, then one suspect's undo and inject
            raise OutOfTime("time budget exhausted (test)")
        return real(*a, **k)

    monkeypatch.setattr(runner, "run_metric", limited)
    pkg = investigate(bundles / "running_example", tmp_path / "o", Options(config=load_config()))
    assert pkg.replay.status == "partial" and "stopped" in pkg.replay.detail
    assert len(pkg.replay.per_suspect) == 1


def test_a_slow_model_cannot_starve_replay(bundles: Path, tmp_path: Path) -> None:
    """A model that uses every second it is given must still leave replay enough time to prove the cause."""
    import time

    from alibi.llm.provider import ProviderUnavailable

    class SlowModel:
        name, model = "slow", "slow-0"
        timeout = 120.0
        deadline: float | None = None

        def complete(self, *a: object) -> object:
            time.sleep(self.timeout)
            raise ProviderUnavailable("timed out")

    options = Options(config=_cfg(wall_clock_seconds=24.0), provider=SlowModel())  # type: ignore[arg-type]
    pkg = investigate(bundles / "running_example", tmp_path / "o", options)
    assert pkg.replay.status == "complete"
    assert pkg.confidence["level"] == "PROVEN"
    assert pkg.budget["exhausted"] == []
    assert pkg.usage["llm_failed_asks"] >= 1
