"""HTTP providers using only the standard library.

NOT YET EXERCISED against a real API: no provider or key has been chosen for this project. They are
small on purpose so the request shape is easy to check. Keys are read from the environment or `.env`.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

from alibi.config import REPO_ROOT
from alibi.llm.provider import Completion, ProviderUnavailable


def _env(name: str) -> str:
    if name in os.environ:
        return os.environ[name]
    env_file = REPO_ROOT / ".env"
    if env_file.is_file():
        for line in Path(env_file).read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == name:
                return v.strip().strip('"').strip("'")
    raise ProviderUnavailable(f"{name} is not set (put it in .env, never in code or chat)")


def _post(url: str, headers: dict[str, str], body: dict, timeout: float = 120) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise ProviderUnavailable(f"HTTP {exc.code} from {url}") from exc
    except urllib.error.URLError as exc:
        raise ProviderUnavailable(f"cannot reach {url}: {exc.reason}") from exc


class AnthropicProvider:
    name = "anthropic"
    timeout: float = 120.0

    def __init__(self, model: str) -> None:
        self.model = model
        self._key = _env("ANTHROPIC_API_KEY")

    def complete(self, prompt_id: str, system: str, user: str, max_tokens: int, temperature: float) -> Completion:
        data = _post(
            "https://api.anthropic.com/v1/messages",
            {"x-api-key": self._key, "anthropic-version": "2023-06-01"},
            {
                "model": self.model,
                "max_tokens": max_tokens,
                # No temperature: current Claude models reject sampling parameters (HTTP 400). Determinism in Alibi
                # comes from code-set confidence and schema validation, not from sampling settings.
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
            self.timeout,
        )
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage", {})
        return Completion(
            text, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0)), data.get("model", self.model)
        )


class OpenAICompatibleProvider:
    name = "openai_compatible"
    timeout: float = 120.0

    def __init__(self, model: str) -> None:
        self.model = model
        self._key = _env("LLM_API_KEY")
        self._base = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")

    def complete(self, prompt_id: str, system: str, user: str, max_tokens: int, temperature: float) -> Completion:
        data = _post(
            f"{self._base}/chat/completions",
            {"authorization": f"Bearer {self._key}"},
            {
                "model": self.model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            },
            self.timeout,
        )
        text = data["choices"][0]["message"]["content"] or ""
        usage = data.get("usage", {})
        return Completion(
            text, int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0)), data.get("model", self.model)
        )
