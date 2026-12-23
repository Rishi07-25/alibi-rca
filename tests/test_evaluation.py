"""The scorer: what counts as correct, high-confidence wrong, and claims backed."""

from __future__ import annotations

from evaluation.score import Prediction, score_one, summarise

INC = {"incident": "i", "verdict": "incident", "expected_level": "PROVEN", "causes": [{"id": "C1", "component": "kpi"}]}
PAIR = INC | {"causes": [{"id": "C1", "component": "kpi"}, {"id": None, "component": "landing"}]}
ALARM = {"incident": "a", "verdict": "false_alarm", "expected_level": None, "causes": []}
MISSING = {"incident": "m", "verdict": "incident", "expected_level": "UNKNOWN", "causes": [{"id": "C1", "component": "kpi"}]}


def test_correct_root_cause_and_level() -> None:
    r = score_one(INC, Prediction("incident", "PROVEN", [{"id": "C1"}]))
    assert r["correct"] and r["level_ok"] and not r["high_confidence_wrong"]


def test_wrong_root_cause_at_high_confidence_is_counted() -> None:
    r = score_one(INC, Prediction("incident", "PROVEN", [{"id": "X"}]))
    assert not r["correct"] and r["high_confidence_wrong"]
    assert not score_one(INC, Prediction("incident", "SUSPECTED", [{"id": "X"}]))["high_confidence_wrong"]


def test_pair_needs_both_and_no_extra() -> None:
    both = [{"id": "C1"}, {"id": "data:x", "component": "landing"}]
    assert score_one(PAIR, Prediction("incident", "PROVEN", both))["correct"]
    one = score_one(PAIR, Prediction("incident", "PROVEN", both[:1]))
    assert not one["correct"] and one["partly"]
    assert not score_one(INC, Prediction("incident", "PROVEN", both))["correct"]


def test_false_alarm_and_missing_evidence() -> None:
    assert score_one(ALARM, Prediction("false_alarm", "NOT_APPLICABLE"))["correct"]
    assert score_one(ALARM, Prediction("incident", None, [{"id": "X"}], claims_high=True))["high_confidence_wrong"]
    assert score_one(MISSING, Prediction("incident", "UNKNOWN"))["correct"]
    assert not score_one(MISSING, Prediction("incident", "SUSPECTED", [{"id": "C1"}]))["correct"]


def test_summary_counts_claims() -> None:
    rows = [score_one(INC, Prediction("incident", "PROVEN", [{"id": "C1"}], cited=4, cited_resolved=3))]
    s = summarise(rows)
    assert s["claims_backed"] == [3, 4] and s["root_cause_correct"] == [1, 1]


def test_llm_versions_count_fallbacks_and_resume_from_cache(tmp_path) -> None:
    """With a provider that always fails, every model version is a fallback, and nothing is reported as a model
    result without saying so. A quota stop marks the run incomplete; --resume reuses the cached incidents."""
    import shutil

    from alibi.config import REPO_ROOT, load_config
    from alibi.llm.provider import Completion, ProviderUnavailable, QuotaExhausted
    from evaluation.run import evaluate_set

    data = tmp_path / "set"
    (data / "bundles").mkdir(parents=True)
    (data / "truth").mkdir()
    shutil.copytree(REPO_ROOT / "examples" / "bundles" / "running_example", data / "bundles" / "running_example")
    shutil.copy(REPO_ROOT / "examples" / "truth" / "running_example.json", data / "truth" / "running_example.json")

    class Down:
        name, model = "down", "d-1"

        def __init__(self, exc: Exception) -> None:
            self.exc = exc

        def complete(self, *a: object) -> Completion:
            raise self.exc

    cfg = load_config()
    out = tmp_path / "res"
    evaluate_set(data, out, cfg, repeats=1, no_llm=False, provider=Down(ProviderUnavailable("down")))
    res = __import__("json").loads((out / "results.json").read_text())
    for v in ("alibi_llm", "plain_llm", "alibi_llm_no_replay"):
        assert res["summary"][v]["llm_fallbacks"][:2] == [1, 1]
    assert res["incomplete"] is None

    out2 = tmp_path / "res2"
    evaluate_set(data, out2, cfg, repeats=1, no_llm=False, provider=Down(QuotaExhausted("quota")))
    res2 = __import__("json").loads((out2 / "results.json").read_text())
    assert res2["incomplete"] and "alibi_llm" not in res2["summary"]

    md = evaluate_set(data, out, cfg, repeats=1, no_llm=False, provider=Down(QuotaExhausted("q")), resume=True)
    assert "INCOMPLETE" not in md  # cached incidents are reused, the failing provider is never called
