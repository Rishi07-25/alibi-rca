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
