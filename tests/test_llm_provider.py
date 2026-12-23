"""HTTP provider behaviour without network: base URL from .env, bounded backoff, quota stop, truncation retry,
key redaction, and that --no-llm still works with an LLM config and no key."""

from __future__ import annotations

import io
import json
import time
import urllib.error
from pathlib import Path

import pytest

from alibi.budget import Budget
from alibi.config import REPO_ROOT, LLMConfig, load_config
from alibi.llm import http_providers as hp
from alibi.llm.client import LLMClient
from alibi.llm.provider import Completion, ProviderUnavailable, QuotaExhausted
from alibi.llm.schemas import BaselineOut
from alibi.trace import Trace

URL = "https://example.invalid/v1/chat/completions"


class _Resp:
    def __init__(self, body: dict) -> None:
        self._b = json.dumps(body).encode()

    def read(self) -> bytes:
        return self._b

    def __enter__(self) -> _Resp:
        return self

    def __exit__(self, *a: object) -> None:
        return None


def _http_error(code: int, body: str = "{}", headers: dict[str, str] | None = None) -> urllib.error.HTTPError:
    import email.message

    msg = email.message.Message()
    for k, v in (headers or {}).items():
        msg[k] = v
    return urllib.error.HTTPError(URL, code, "err", msg, io.BytesIO(body.encode()))


def _opener(*outcomes: object):
    seq = list(outcomes)

    def open_(req: object, timeout: float) -> object:
        item = seq.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return open_


def test_retry_after_is_honoured_and_bounded() -> None:
    waits: list[float] = []
    out = hp._post(
        URL, {}, {}, opener=_opener(_http_error(503, headers={"Retry-After": "3"}), _Resp({"ok": 1})), sleep=waits.append
    )
    assert out == {"ok": 1} and waits == [3.0]


def test_google_retry_delay_and_exponential_fallback() -> None:
    waits: list[float] = []
    body = json.dumps({"error": {"details": [{"retryDelay": "7s"}]}})
    hp._post(URL, {}, {}, opener=_opener(_http_error(429, body), _http_error(503), _Resp({})), sleep=waits.append)
    assert waits == [7.0, 4.0]


def test_backoff_gives_up_after_max_attempts() -> None:
    errors = [_http_error(503) for _ in range(hp.MAX_ATTEMPTS)]
    with pytest.raises(ProviderUnavailable):
        hp._post(URL, {}, {}, opener=_opener(*errors), sleep=lambda s: None)


def test_backoff_never_waits_past_the_deadline() -> None:
    waits: list[float] = []
    with pytest.raises(ProviderUnavailable, match="time budget"):
        hp._post(
            URL,
            {},
            {},
            deadline=time.monotonic() + 10,
            opener=_opener(_http_error(429, headers={"Retry-After": "30"})),
            sleep=waits.append,
        )
    assert waits == []


def test_per_minute_quota_is_retried_not_treated_as_daily() -> None:
    body = json.dumps(
        {
            "error": {
                "message": "Quota exceeded. To increase limits, enable billing.",
                "details": [{"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}, {"retryDelay": "5s"}],
            }
        }
    )
    waits: list[float] = []
    hp._post(URL, {}, {}, opener=_opener(_http_error(429, body), _Resp({})), sleep=waits.append)
    assert waits == [5.0]


def test_daily_quota_is_not_retried() -> None:
    body = json.dumps({"error": {"message": "Quota exceeded", "details": [{"quotaId": "GenerateRequestsPerDayPerProject"}]}})
    with pytest.raises(QuotaExhausted):
        hp._post(URL, {}, {}, opener=_opener(_http_error(429, body)), sleep=lambda s: None)


def test_no_part_of_the_key_reaches_an_error_message() -> None:
    key = "AQ.secretkeyvalue1234567890"
    body = json.dumps({"error": {"message": f"Incorrect API key provided: {key[:8]}****"}})
    with pytest.raises(ProviderUnavailable) as exc:
        hp._post(URL, {}, {}, opener=_opener(_http_error(401, body)), secret=key)
    assert key[:8] not in str(exc.value)
    body = json.dumps({"error": {"message": f"bad request near {key}"}})
    with pytest.raises(ProviderUnavailable) as exc:
        hp._post(URL, {}, {}, opener=_opener(_http_error(400, body)), secret=key)
    assert key not in str(exc.value)


def test_base_url_is_read_from_dotenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".env").write_text('LLM_API_KEY="k"\nLLM_BASE_URL=https://llm.example.invalid/v1/\n')
    monkeypatch.setattr(hp, "REPO_ROOT", tmp_path)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    p = hp.OpenAICompatibleProvider("m")
    assert p.base_url == "https://llm.example.invalid/v1"


def test_request_omits_temperature_when_unset_and_sends_reasoning_effort(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.invalid/v1")
    sent: list[dict] = []

    def fake_post(url: str, headers: dict, body: dict, *a: object, **k: object) -> dict:
        sent.append(body)
        reply = {"choices": [{"message": {"content": "{}"}, "finish_reason": "length"}], "usage": {"prompt_tokens": 5}}
        reply["usage"]["completion_tokens_details"] = {"reasoning_tokens": 9}
        return reply

    monkeypatch.setattr(hp, "_post", fake_post)
    out = hp.OpenAICompatibleProvider("m", reasoning_effort="low").complete("p", "s", "u", 100, None)
    assert "temperature" not in sent[0] and sent[0]["reasoning_effort"] == "low"
    assert out.truncated and out.reasoning_tokens == 9


def test_thinking_tokens_from_total_count_as_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "k")
    reply = {
        "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 13, "completion_tokens": 5, "total_tokens": 141},
    }
    monkeypatch.setattr(hp, "_post", lambda *a, **k: reply)
    out = hp.OpenAICompatibleProvider("m").complete("p", "s", "u", 100, None)
    assert out.reasoning_tokens == 123 and out.tokens_out == 128 and out.tokens_in == 13


class _Scripted:
    name, model = "scripted", "s-1"

    def __init__(self, replies: list[Completion]) -> None:
        self.replies, self.max_tokens = replies, []

    def complete(self, prompt_id: str, system: str, user: str, max_tokens: int, temperature: float | None) -> Completion:
        self.max_tokens.append(max_tokens)
        return self.replies.pop(0)


def _client(provider: object, **cfg: object) -> LLMClient:
    llm = LLMConfig(provider="fake", model="x", **cfg)  # type: ignore[arg-type]
    return LLMClient(provider, llm, Budget(load_config().budget), Trace())  # type: ignore[arg-type]


def test_truncated_reply_is_retried_with_more_room_and_counted() -> None:
    good = json.dumps({"verdict": "incident", "root_cause_id": None, "explanation": "x", "confidence": "low", "tool_calls": []})
    prov = _Scripted([Completion('{"verdict": "inc', 10, 2000, "s-1", truncated=True), Completion(good, 10, 50, "s-1")])
    client = _client(prov, max_output_tokens=2000, truncation_headroom=3000)
    out = client.ask("baseline.v1", BaselineOut, "t", tools="", signal="", files="", results="", remaining="1")
    assert out is not None and prov.max_tokens == [2000, 5000]
    assert client.truncated == 1 and client.failures == 0


def test_provider_failure_counts_as_fallback_and_quota_stops_later_calls() -> None:
    class Down:
        name, model = "down", "d"

        def complete(self, *a: object) -> Completion:
            raise QuotaExhausted("quota")

    client = _client(Down())
    kw = {"tools": "", "signal": "", "files": "", "results": "", "remaining": "1"}
    assert client.ask("baseline.v1", BaselineOut, "t", **kw) is None
    assert client.ask("baseline.v1", BaselineOut, "t", **kw) is None
    assert client.failures == 2 and client.quota_exhausted and client.calls == 0


def test_no_llm_works_with_the_gemini_config_and_no_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from alibi.cli import app

    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr(hp, "REPO_ROOT", tmp_path)  # no .env here
    bundle = REPO_ROOT / "examples" / "bundles" / "running_example"
    args = ["investigate", str(bundle), "--out", str(tmp_path / "o"), "--config", str(REPO_ROOT / "config" / "gemini.yaml")]
    for extra in (["--no-llm"], []):  # without --no-llm and without a key it must fall back, not crash
        res = CliRunner().invoke(app, args + extra)
        assert res.exit_code == 0, res.output
        pkg = json.loads((tmp_path / "o" / "package.json").read_text())
        assert pkg["usage"]["mode"] == "reduced_no_llm" and pkg["usage"]["llm_calls"] == 0


def test_connect_tries_ipv4_first_and_limits_the_wait(monkeypatch) -> None:
    """A dead IPv6 route must not use up the read timeout before IPv4 is tried."""
    import socket

    from alibi.llm import http_providers as hp

    infos = [
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 9, 0, 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 9)),
    ]
    monkeypatch.setattr(hp.socket, "getaddrinfo", lambda *a, **k: list(infos))
    tried: list[tuple[int, float]] = []

    class FakeSocket:
        def __init__(self, family, kind, proto) -> None:
            self.family = family

        def settimeout(self, seconds) -> None:
            self.timeout = seconds

        def connect(self, addr) -> None:
            tried.append((self.family, self.timeout))
            if self.family == socket.AF_INET:
                raise OSError("refused")

        def close(self) -> None:
            pass

    monkeypatch.setattr(hp.socket, "socket", FakeSocket)
    sock = hp._connect(("example.test", 443), 120)
    assert tried == [(socket.AF_INET, 5.0), (socket.AF_INET6, 5.0)]
    assert sock.timeout == 120


def test_requests_still_go_through_a_proxy(monkeypatch) -> None:
    """The faster connect must not skip the proxy that a company network requires."""
    import socket
    import threading

    from alibi.llm import http_providers as hp

    server = socket.create_server(("127.0.0.1", 0))
    seen: list[bytes] = []

    def serve() -> None:
        conn, _ = server.accept()
        with conn:
            seen.append(conn.recv(4096))
            conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    for name in ("https_proxy", "HTTPS_PROXY"):
        monkeypatch.setenv(name, f"http://127.0.0.1:{server.getsockname()[1]}")
    with pytest.raises(OSError):
        hp._open(urllib.request.Request("https://model.example/v1"), timeout=5)
    thread.join(5)
    server.close()
    assert seen[0].startswith(b"CONNECT model.example:443")
