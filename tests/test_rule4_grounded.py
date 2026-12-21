"""Rule 4: every claim cites retrieved evidence; quotes must match; failing root-cause claims force UNKNOWN."""

from __future__ import annotations

import json
from pathlib import Path

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config
from alibi.diagnose.citations import Claim, check_claims
from alibi.evidence import EvidenceStore
from alibi.llm.fake import FakeProvider


def test_checker_removes_unretrieved_ids_and_bad_quotes() -> None:
    store = EvidenceStore()
    store.register_file("logs/a.log", "2026-01-01T00:00:00Z ERROR something broke\nline two\n")
    claims = [
        Claim("chain", "ok", ["logs/a.log#L1"], [("logs/a.log#L1", "something   BROKE")]),
        Claim("chain", "fake id", ["logs/a.log#L99"]),
        Claim("chain", "never read", ["other.log#L1"]),
        Claim("chain", "bad quote", ["logs/a.log#L2"], [("logs/a.log#L2", "something broke")]),
        Claim("chain", "no cite", []),
    ]
    res = check_claims(claims, store)
    assert [c.text for c in res.kept] == ["ok"]
    assert len(res.removed) == 4


def _diagnosis(root_id: str, evidence: list[str], quote: dict | None) -> str:
    return json.dumps(
        {
            "root_cause_suspect_id": root_id,
            "what": "x",
            "where": "y",
            "why": "z",
            "root_cause_evidence_ids": evidence,
            "root_cause_quote": quote,
            "causal_chain": [{"text": "invented step", "evidence_ids": ["made/up.log#L1"]}],
        }
    )


def _leader(bundles: Path, tmp: Path) -> str:
    pkg = investigate(bundles / "running_example", tmp / "plain", Options(config=load_config()))
    assert pkg.root_cause is not None
    return pkg.root_cause.suspect_id


def test_fabricated_root_cause_citation_lowers_to_unknown(bundles: Path, tmp_path: Path) -> None:
    leader = _leader(bundles, tmp_path)
    fake = FakeProvider(scripts={"diagnosis.v1": [_diagnosis(leader, ["changes.json#r999"], None)]})
    pkg = investigate(bundles / "running_example", tmp_path / "out", Options(config=load_config(), provider=fake))
    assert pkg.confidence["level"] == "UNKNOWN"
    assert pkg.root_cause is None
    assert any("never retrieved" in c["reason"] for c in pkg.removed_claims)


def test_misquoted_root_cause_lowers_to_unknown(bundles: Path, tmp_path: Path) -> None:
    leader = _leader(bundles, tmp_path)
    quote = {"evidence_id": "signal.json#r0", "text": "this sentence is not in the signal"}
    fake = FakeProvider(scripts={"diagnosis.v1": [_diagnosis(leader, ["signal.json#r0"], quote)]})
    pkg = investigate(bundles / "running_example", tmp_path / "out", Options(config=load_config(), provider=fake))
    assert pkg.confidence["level"] == "UNKNOWN"


def test_valid_llm_diagnosis_keeps_level_and_drops_only_bad_chain_step(bundles: Path, tmp_path: Path) -> None:
    leader = _leader(bundles, tmp_path)
    fake = FakeProvider(scripts={"diagnosis.v1": [_diagnosis(leader, ["signal.json#r0"], None)]})
    pkg = investigate(bundles / "running_example", tmp_path / "out", Options(config=load_config(), provider=fake))
    assert pkg.confidence["level"] == "PROVEN"
    assert all(step.text != "invented step" for step in pkg.causal_chain)
    assert any(c["text"] == "invented step" for c in pkg.removed_claims)


def test_every_cited_id_in_package_resolves(run_once) -> None:
    pkg, _ = run_once("running_example")
    ids = {e.id for e in pkg.evidence}
    cited = list(pkg.verdict_evidence)
    for step in pkg.causal_chain:
        cited += step.evidence_ids
    for s in pkg.suspects:
        cited += s.evidence_ids
    assert set(cited) <= ids
