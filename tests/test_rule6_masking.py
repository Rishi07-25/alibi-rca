"""Rule 6: secrets and personal data are masked at the gateway, before the LLM, the trace or any report."""

from __future__ import annotations

from pathlib import Path

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config
from alibi.gateway.masking import Masker
from alibi.llm.fake import FakeProvider

RAW = [
    "lakshmi.n@example.com",
    "98404 12345",
    "sk_live_9f8e7d6c5b4a39281706",
    "abcdEFGH1234ijklMNOP5678qrst",
    "hunter2-prod-!x",
    "Lakshmi Narayanan",
]


def test_no_raw_secret_in_any_output(bundles: Path, tmp_path: Path) -> None:
    fake = FakeProvider()
    out = tmp_path / "out"
    investigate(bundles / "t_pii", out, Options(config=load_config(), provider=fake))
    sent = "\n".join(u for _, u in fake.calls)
    for f in ("package.json", "report.html", "trace.jsonl"):
        text = (out / f).read_text()
        for raw in RAW:
            assert raw not in text, f"{raw!r} leaked into {f}"
    for raw in RAW:
        assert raw not in sent, f"{raw!r} was sent to the LLM"


def test_placeholders_are_stable_for_correlation() -> None:
    m = Masker()
    a = m.mask("user bob@x.example failed; retry by bob@x.example; other carol@y.example")
    assert a.count("<EMAIL_1>") == 2 and "<EMAIL_2>" in a


def test_common_secret_shapes() -> None:
    m = Masker()
    text = m.mask(
        "password=s3cr3tpass api_key: AKIAABCDEFGHIJKLMNOP Bearer eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.SflKxwRJSMeKKF2QT4 "
        "postgres://admin:pa55word@db:5432/x +91 98765 43210 4111 1111 1111 1111"
    )
    for raw in ("s3cr3tpass", "AKIAABCDEFGHIJKLMNOP", "SflKxwRJSMeKKF2QT4", "pa55word", "98765 43210", "4111 1111 1111 1111"):
        assert raw not in text


def test_timestamps_and_metrics_survive_masking() -> None:
    m = Masker()
    line = "2026-11-11T08:00:00+05:30 INFO [job] loaded batch rows=212 window=60m value=0.9665 epoch=1735000000"
    assert m.mask(line) == line


def test_csv_personal_columns_masked() -> None:
    m = Masker()
    out = m.mask_csv("parcel_id,customer_name,email\nP1,Ravi Kumar,ravi@x.example\n")
    assert "Ravi Kumar" not in out and "ravi@x.example" not in out and "P1" in out
