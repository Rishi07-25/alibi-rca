"""The planned model runner: fixed order, daily request cap, cost stop, every attempt recorded. No network."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from alibi.config import REPO_ROOT, load_config
from alibi.llm.provider import Completion, ProviderUnavailable, RequestCapReached
from evaluation import llm_run


class Counting:
    """Stands in for the HTTP provider: counts requests, honours the runner's cap, then fails like a dead model."""

    name, model = "openai_compatible", "gemini-3.6-flash"

    def __init__(self) -> None:
        self.requests, self.request_cap, self.timeout = 0, None, 120.0

    def complete(self, *a: object) -> Completion:
        if self.request_cap is not None and self.requests >= self.request_cap:
            raise RequestCapReached("cap")
        self.requests += 1
        raise ProviderUnavailable("down")


@pytest.fixture()
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for n in ("a", "b", "c"):
        d = tmp_path / "data" / "s"
        shutil.copytree(REPO_ROOT / "examples" / "bundles" / "running_example", d / "bundles" / n)
        (d / "truth").mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / "examples" / "truth" / "running_example.json", d / "truth" / f"{n}.json")
    monkeypatch.setattr(llm_run, "DATA", tmp_path / "data")
    monkeypatch.setattr(llm_run, "RESULTS", tmp_path / "res")
    monkeypatch.setattr(llm_run, "PLANS", tmp_path / "plans")
    monkeypatch.setattr(llm_run, "LEDGER", tmp_path / "res" / "ledger.json")
    return tmp_path


def test_order_is_fixed_by_the_seed(world: Path) -> None:
    first = json.loads(llm_run.make_order("s", 7).read_text())
    again = json.loads(llm_run.make_order("s", 7).read_text())
    assert first["order"] == again["order"] and sorted(first["order"]) == ["a", "b", "c"] and first["seed"] == 7


def test_free_plan_never_starts_an_incident_it_cannot_finish_today(world: Path) -> None:
    llm_run.make_order("s", 7)
    cfg = load_config(REPO_ROOT / "config" / "gemini.yaml")
    prov = Counting()
    log = llm_run.run("free", ["s"], cfg, prov, 5.0, daily_limit=7)  # room to start one incident of up to 6 requests
    done = list((world / "res" / "s" / "_llm_cache" / "alibi_llm").glob("*.json"))
    used = llm_run.requests_today("gemini-3.6-flash")
    assert 1 <= len(done) < 3 and "stopped before" in log
    assert used <= 7 and 7 - used < llm_run.REQUEST_CAP["alibi_llm"]  # stopped only because a full incident won't fit
    attempts = (world / "res" / "s" / "attempts.jsonl").read_text().splitlines()
    assert len(attempts) == len(done) and all(json.loads(a)["fallback"] for a in attempts)
    md = llm_run.score("s", "gemini-3.6-flash")
    assert "not run yet" in md and f"| {len(done)}/{len(done)} |" in md  # every fallback is reported, not hidden


def test_billed_plan_stops_before_the_cost_cap(world: Path) -> None:
    llm_run.make_order("s", 7)
    cfg = load_config(REPO_ROOT / "config" / "gemini.yaml")
    log = llm_run.run("billed", ["s"], cfg, Counting(), max_usd=0.01, daily_limit=10_000)
    assert "stopped before" in log and not (world / "res" / "s" / "_llm_cache").exists()
