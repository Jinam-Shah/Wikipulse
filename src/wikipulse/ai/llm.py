"""LLM access for Phase 9: a small Gemini REST client, a JSON-reply parser, and a call log
with a daily budget so the free tier is never exceeded.

Gemini is called over plain HTTPS (no SDK): one endpoint, one header, JSON in and out.
The API key comes from the GEMINI_API_KEY environment variable and is sent in the
`x-goog-api-key` header, so it never appears in a URL or a log line.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

log = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class LLMError(Exception):
    """The model could not produce a usable reply (HTTP error, blocked, bad JSON...)."""


class BudgetExceeded(LLMError):
    """The daily request budget is used up."""


@dataclass(frozen=True)
class LLMReply:
    data: dict
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None


class LLM(Protocol):
    model: str

    def generate_json(self, system: str, prompt: str, *, temperature: float = 0.2) -> LLMReply:
        """Return the model's reply parsed as a JSON object."""
        ...


_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def parse_json_reply(text: str) -> dict:
    """Parse a JSON object from a model reply, tolerating ```json fences and extra prose."""
    cleaned = _FENCE.sub("", text.strip())
    try:
        obj = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start < 0 or end <= start:
            raise LLMError(f"reply is not JSON: {text[:200]!r}") from None
        try:
            obj = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMError(f"reply is not JSON: {text[:200]!r}") from exc
    if not isinstance(obj, dict):
        raise LLMError("reply JSON is not an object")
    return obj


class GeminiClient:
    """Gemini `generateContent` over REST, paced under `max_per_minute`, retrying 429/5xx."""

    def __init__(
        self,
        api_key: str,
        model: str,
        client: httpx.Client | None = None,
        *,
        max_per_minute: int = 10,
        max_retries: int = 3,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        if not api_key:
            raise ValueError("GEMINI_API_KEY is empty")
        self.model = model
        self.client = client or httpx.Client(timeout=60.0)
        self._headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
        self.min_interval = 60.0 / max_per_minute
        self.max_retries = max_retries
        self.sleep = sleep
        self.clock = clock
        self._last = float("-inf")

    def _post(self, body: dict) -> httpx.Response:
        delay = 5.0
        url = GEMINI_URL.format(model=self.model)
        for attempt in range(self.max_retries + 1):
            wait = self._last + self.min_interval - self.clock()
            if wait > 0:
                self.sleep(wait)
            self._last = self.clock()
            try:
                resp = self.client.post(url, json=body, headers=self._headers)
            except httpx.TransportError as exc:
                log.warning("gemini request failed (%s); retrying", exc)
                self.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                retry_after = resp.headers.get("Retry-After")
                pause = float(retry_after) if retry_after else delay
                log.warning("gemini HTTP %d; waiting %.0fs (attempt %d)", resp.status_code, pause,
                            attempt + 1)  # fmt: skip
                self.sleep(pause)
                delay = min(delay * 2, 60)
                continue
            return resp
        raise LLMError(f"gemini still failing after {self.max_retries + 1} attempts")

    def generate_json(self, system: str, prompt: str, *, temperature: float = 0.2) -> LLMReply:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": 2048,
                "responseMimeType": "application/json",
            },
        }
        started = time.monotonic()
        resp = self._post(body)
        latency_ms = int((time.monotonic() - started) * 1000)
        if resp.status_code != 200:
            # The error body names the problem (bad key, unknown model...); never the key.
            raise LLMError(f"gemini HTTP {resp.status_code}: {resp.text[:300]}")
        payload = resp.json()
        candidates = payload.get("candidates") or []
        if not candidates:
            reason = (payload.get("promptFeedback") or {}).get("blockReason", "no candidates")
            raise LLMError(f"gemini returned no answer ({reason})")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text:
            raise LLMError(f"gemini answer is empty ({candidates[0].get('finishReason')})")
        usage = payload.get("usageMetadata") or {}
        return LLMReply(
            data=parse_json_reply(text),
            model=payload.get("modelVersion") or self.model,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
            latency_ms=latency_ms,
        )

    def list_models(self) -> list[str]:
        """Model ids this key can call with generateContent (for `python -m wikipulse.ai check`)."""
        names: list[str] = []
        token = None
        while True:
            resp = self.client.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"pageSize": 1000, **({"pageToken": token} if token else {})},
                headers=self._headers,
            )
            if resp.status_code != 200:
                raise LLMError(f"gemini HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            names += [
                m["name"].removeprefix("models/")
                for m in data.get("models", [])
                if "generateContent" in m.get("supportedGenerationMethods", [])
            ]
            token = data.get("nextPageToken")
            if not token:
                return names


class LoggedLLM:
    """Wraps an LLM: enforces a daily request budget and records every call in `llm_calls`."""

    def __init__(self, inner: LLM, conn: Any, *, max_per_day: int = 200):
        self.inner = inner
        self.conn = conn
        self.max_per_day = max_per_day
        self.model = inner.model

    def used_today(self) -> int:
        return self.conn.execute(
            "SELECT count(*) FROM llm_calls WHERE created_at >= date_trunc('day', now())"
        ).fetchone()[0]

    def generate_json(
        self, system: str, prompt: str, *, purpose: str, temperature: float = 0.2
    ) -> LLMReply:
        if self.used_today() >= self.max_per_day:
            raise BudgetExceeded(f"daily LLM budget of {self.max_per_day} requests used up")
        started = time.monotonic()
        try:
            reply = self.inner.generate_json(system, prompt, temperature=temperature)
        except LLMError as exc:
            self._log(purpose, "error", None, None, int((time.monotonic() - started) * 1000),
                      str(exc)[:500])  # fmt: skip
            raise
        self._log(purpose, "ok", reply.input_tokens, reply.output_tokens,
                  reply.latency_ms or int((time.monotonic() - started) * 1000), None)  # fmt: skip
        return reply

    def _log(self, purpose, status, tin, tout, latency_ms, error):
        self.conn.execute(
            "INSERT INTO llm_calls (purpose, model, status, input_tokens, output_tokens, "
            "latency_ms, error) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (purpose, self.model, status, tin, tout, latency_ms, error),
        )


def from_settings(settings: Any, conn: Any) -> LoggedLLM | None:
    """The configured LLM, or None when no API key is set (features then fall back)."""
    if not settings.gemini_api_key:
        return None
    client = GeminiClient(
        settings.gemini_api_key, settings.gemini_model, max_per_minute=settings.gemini_rpm
    )
    return LoggedLLM(client, conn, max_per_day=settings.gemini_max_per_day)
