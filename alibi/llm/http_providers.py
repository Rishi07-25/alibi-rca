"""HTTP providers using only the standard library.

Exercised against a real API only through the OpenAI-compatible provider (Google Gemini's endpoint, 2026-12-23).
The Anthropic provider has not been run with a real key. Keys and the base URL are read from the environment or
`.env`, never from config or code.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from email.utils import parsedate_to_datetime
from pathlib import Path

from alibi.config import REPO_ROOT
from alibi.llm.provider import Completion, ProviderUnavailable, QuotaExhausted, RequestCapReached

RETRY_STATUSES = (429, 500, 502, 503, 504)
MAX_ATTEMPTS = 4  # one call plus at most three waits; bounded further by the time budget
MAX_WAIT_SECONDS = 60.0
# macOS system bundle; used only when Python ships without a CA store (python.org builds). Verification stays on.
_SYSTEM_CA_FILES = ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt")


def _env(name: str, default: str | None = None) -> str:
    if name in os.environ:
        return os.environ[name]
    env_file = REPO_ROOT / ".env"
    if env_file.is_file():
        for line in Path(env_file).read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == name:
                return v.strip().strip('"').strip("'")
    if default is not None:
        return default
    raise ProviderUnavailable(f"{name} is not set (put it in .env, never in code or chat)")


def _ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if not ctx.get_ca_certs():
        for path in _SYSTEM_CA_FILES:
            if os.path.isfile(path):
                ctx.load_verify_locations(cafile=path)
                break
    return ctx


CONNECT_TIMEOUT_SECONDS = 5.0  # per address; a broken IPv6 route must not eat the time budget


def _connect(address: tuple[str, int], timeout: float | None, source_address: object = None) -> socket.socket:
    """Like socket.create_connection, but IPv4 first and with a short connect timeout for each address.

    The standard library gives every address the full read timeout in resolver order, so a dead IPv6 route stalled
    each call for minutes before IPv4 was tried (seen on 2026-12-23)."""
    infos = socket.getaddrinfo(*address, type=socket.SOCK_STREAM)
    infos.sort(key=lambda i: i[0] != socket.AF_INET)
    last: OSError | None = None
    for family, kind, proto, _, addr in infos:
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(min(CONNECT_TIMEOUT_SECONDS, timeout or CONNECT_TIMEOUT_SECONDS))
            sock.connect(addr)
            sock.settimeout(timeout)
            return sock
        except OSError as exc:
            last = exc
            sock.close()
    raise last or OSError(f"no address for {address[0]}")


def _quick(kind: type[http.client.HTTPConnection]) -> Callable[..., http.client.HTTPConnection]:
    """A connection that differs from the standard one only in how it opens the socket (proxies and TLS unchanged)."""

    def make(host: str, **kwargs: object) -> http.client.HTTPConnection:
        conn = kind(host, **kwargs)  # type: ignore[arg-type]
        conn._create_connection = _connect  # type: ignore[attr-defined]
        return conn

    return make


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(_quick(http.client.HTTPSConnection), req, context=_ssl_context())  # type: ignore[arg-type]


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(_quick(http.client.HTTPConnection), req)  # type: ignore[arg-type]


def _open(req: urllib.request.Request, timeout: float) -> http.client.HTTPResponse:
    return urllib.request.build_opener(_HTTPSHandler(), _HTTPHandler()).open(req, timeout=timeout)


def _retry_after(headers: object, body: str) -> float | None:
    """Seconds to wait from a Retry-After header (seconds or HTTP date) or a Google `retryDelay` ("12s")."""
    value = headers.get("retry-after") if hasattr(headers, "get") else None  # type: ignore[union-attr]
    if value:
        try:
            return max(0.0, float(value))
        except ValueError:
            try:
                return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
            except (TypeError, ValueError):
                pass
    marker = body.find('"retryDelay"')
    if marker >= 0:
        digits = "".join(ch for ch in body[marker + 12 : marker + 40].split("s")[0] if ch.isdigit() or ch == ".")
        try:
            return float(digits)
        except ValueError:
            return None
    return None


def _post(
    url: str,
    headers: dict[str, str],
    body: dict,
    timeout: float = 120,
    deadline: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    opener: Callable[..., object] | None = None,
    secret: str = "",
    on_attempt: Callable[[], None] | None = None,
) -> dict:
    """POST JSON. Retries 429/5xx with bounded backoff that honours Retry-After, but never past `deadline`
    (a time.monotonic() value). A daily or per-project quota is not retried: it raises QuotaExhausted."""
    data = json.dumps(body).encode()
    open_ = opener or _open
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if on_attempt is not None:  # counts every HTTP request (retries too) and may refuse one over a cap
            on_attempt()
        req = urllib.request.Request(url, data=data, headers={"content-type": "application/json", **headers})
        left = None if deadline is None else deadline - time.monotonic()
        if left is not None and left <= 1:
            raise ProviderUnavailable("time budget used up before the model call")
        try:
            with open_(req, timeout=timeout if left is None else max(1.0, min(timeout, left))) as resp:  # type: ignore[attr-defined]
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            text = ""
            with contextlib.suppress(Exception):  # the body is only used to explain the error
                text = exc.read().decode(errors="replace")[:4000]
            quotas = sorted(set(re.findall(r'"quotaId"\s*:\s*"([^"]+)"', text)))
            if exc.code == 429 and any("PerDay" in q for q in quotas):
                raise QuotaExhausted(f"HTTP 429 from {url}: daily quota reached ({', '.join(quotas)})") from exc
            if exc.code not in RETRY_STATUSES or attempt == MAX_ATTEMPTS:
                raise ProviderUnavailable(f"HTTP {exc.code} from {url}: {_short(text, secret)} {quotas or ''}") from exc
            wait = _retry_after(exc.headers, text)
            wait = min(MAX_WAIT_SECONDS, wait if wait is not None else 2.0 * 2 ** (attempt - 1))
            if deadline is not None and time.monotonic() + wait > deadline - 2:
                raise ProviderUnavailable(
                    f"HTTP {exc.code} from {url}; waiting {wait:.0f}s would exceed the time budget"
                ) from exc
            sleep(wait)
        except urllib.error.URLError as exc:
            raise ProviderUnavailable(f"cannot reach {url}: {exc.reason}") from exc
        except TimeoutError as exc:
            raise ProviderUnavailable(f"timed out calling {url}") from exc
    raise ProviderUnavailable(f"no reply from {url}")  # pragma: no cover - loop always returns or raises


def _short(text: str, secret: str = "") -> str:
    """A short, key-free explanation from an error body. Providers sometimes echo part of the key back."""
    try:
        err = json.loads(text)
        err = err[0] if isinstance(err, list) else err
        msg = str(err.get("error", {}).get("message", ""))
    except (ValueError, AttributeError, IndexError):
        msg = text
    if "api key" in msg.lower() or "api_key" in msg.lower():
        return "the API key was rejected (details withheld so no part of the key is logged)"
    if secret:
        msg = msg.replace(secret, "<KEY>")
    return msg[:200]


class AnthropicProvider:
    name = "anthropic"
    timeout: float = 120.0
    deadline: float | None = None

    def __init__(self, model: str, **_: object) -> None:
        self.model = model
        self._key = _env("ANTHROPIC_API_KEY")

    def complete(self, prompt_id: str, system: str, user: str, max_tokens: int, temperature: float | None) -> Completion:
        data = _post(
            "https://api.anthropic.com/v1/messages",
            {"x-api-key": self._key, "anthropic-version": "2023-06-01"},
            {
                "model": self.model,
                "max_tokens": max_tokens,
                # No temperature: current Claude models reject sampling parameters (HTTP 400).
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
            self.timeout,
            self.deadline,
            secret=self._key,
        )
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage", {})
        return Completion(
            text,
            int(usage.get("input_tokens", 0)),
            int(usage.get("output_tokens", 0)),
            data.get("model", self.model),
            truncated=data.get("stop_reason") == "max_tokens",
        )


class OpenAICompatibleProvider:
    """Any /chat/completions endpoint. Base URL from LLM_BASE_URL (environment or .env), default OpenAI."""

    name = "openai_compatible"
    timeout: float = 120.0
    deadline: float | None = None

    def __init__(
        self,
        model: str,
        reasoning_effort: str | None = None,
        min_seconds_between_calls: float = 0.0,
        base: str | None = None,
        key: str | None = None,
    ) -> None:
        self.model = model
        self.reasoning_effort = reasoning_effort
        self.min_gap = min_seconds_between_calls
        self._key = key or _env("LLM_API_KEY")
        self._base = (base or _env("LLM_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        self._last_call = 0.0
        self.requests = 0  # HTTP requests sent, retries included (a free tier counts each one)
        self.request_cap: int | None = None  # set by a runner; a request over the cap is refused, not sent

    def _count_request(self) -> None:
        if self.request_cap is not None and self.requests >= self.request_cap:
            raise RequestCapReached(f"request cap of {self.request_cap} reached; request not sent")
        self.requests += 1

    @property
    def base_url(self) -> str:
        return self._base

    def complete(self, prompt_id: str, system: str, user: str, max_tokens: int, temperature: float | None) -> Completion:
        body: dict[str, object] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if temperature is not None:
            body["temperature"] = temperature
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        gap = self.min_gap - (time.monotonic() - self._last_call)
        if gap > 0:  # stay under a free tier's requests-per-minute limit
            if self.deadline is not None and time.monotonic() + gap > self.deadline - 2:
                raise ProviderUnavailable("waiting for the rate limit would exceed the time budget")
            time.sleep(gap)
        self._last_call = time.monotonic()
        data = _post(
            f"{self._base}/chat/completions",
            {"authorization": f"Bearer {self._key}"},
            body,
            self.timeout,
            self.deadline,
            secret=self._key,
            on_attempt=self._count_request,
        )
        choice = (data.get("choices") or [{}])[0]
        text = (choice.get("message") or {}).get("content") or ""
        usage = data.get("usage", {})
        details = usage.get("completion_tokens_details") or {}
        prompt_t, completion_t = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        reasoning = int(details.get("reasoning_tokens", 0) or 0)
        if not reasoning and usage.get("total_tokens"):  # Gemini leaves thinking out of completion_tokens
            reasoning = max(0, int(usage["total_tokens"]) - prompt_t - completion_t)
        return Completion(
            text,
            prompt_t,
            completion_t + reasoning,  # thinking is billed as output, so it counts against the token budget
            data.get("model", self.model),
            truncated=choice.get("finish_reason") == "length",
            reasoning_tokens=reasoning,
        )
