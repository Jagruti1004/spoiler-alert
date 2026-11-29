"""LLM providers behind one small async interface.

    await provider.complete(messages, model, temperature, json_schema=None, max_tokens=...) -> str

Ported from charades-bot/pipeline/charades/providers.py (sync -> async) and trimmed:
- GroqProvider: the only real provider. Plain httpx against Groq's OpenAI-compatible API.
  Free tier only. There is deliberately no paid fallback anywhere in this codebase.
- ScriptedProvider: returns canned replies in order; used by tests.

The Throttle keeps us under the free tier's per-minute limits *before* Groq has to send a
429. When Groq asks us to wait longer than `max_wait_seconds` (usually: the daily quota is
used up) we raise QuotaExhausted with the reset time, so the API can tell the player
"the clue writer is resting, come back in ~N minutes".
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from abc import ABC, abstractmethod
from collections import deque
from typing import Any, Awaitable, Callable

import httpx

log = logging.getLogger(__name__)

Messages = list[dict[str, str]]  # [{"role": "system"|"user"|"assistant", "content": "..."}]


class ProviderError(RuntimeError):
    """The provider failed in a way retrying this round won't fix (network, 5xx, bad key)."""


class QuotaExhausted(ProviderError):
    """Free quota used up. `retry_after` = seconds until Groq says we can try again."""

    def __init__(self, message: str, retry_after: float):
        super().__init__(message)
        self.retry_after = retry_after


class Provider(ABC):
    name: str = "base"

    @abstractmethod
    async def complete(
        self,
        messages: Messages,
        model: str,
        temperature: float,
        json_schema: dict[str, Any] | None = None,
        max_tokens: int = 2000,
        extra: dict[str, Any] | None = None,
    ) -> str: ...

    def has_capacity(self, model: str, est_tokens: int) -> bool:
        """Could a call of ~est_tokens start right now without waiting? Used to route a
        round to whichever free model has spare per-minute capacity (DECISIONS_LOG D18)."""
        return True


# ---------------------------------------------------------------- throttle


class Throttle:
    """Sliding 60-second window over requests and tokens.

    Before a call we estimate its tokens (prompt chars / 4 + max completion tokens);
    after the call we replace the estimate with the real `usage.total_tokens`.
    `clock` and `sleep` are injectable so tests never actually wait.
    """

    WINDOW = 60.0

    def __init__(
        self,
        rpm: int,
        tpm: int,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.rpm, self.tpm = rpm, tpm
        self.clock, self.sleep = clock, sleep
        self.events: deque[list[float]] = deque()  # [timestamp, tokens]
        self._lock = asyncio.Lock()

    def _prune(self, now: float) -> None:
        while self.events and now - self.events[0][0] >= self.WINDOW:
            self.events.popleft()

    async def acquire(self, est_tokens: int) -> list[float]:
        est_tokens = min(est_tokens, self.tpm)  # one huge request must still be allowed
        async with self._lock:
            while True:
                now = self.clock()
                self._prune(now)
                used = sum(e[1] for e in self.events)
                if len(self.events) < self.rpm and used + est_tokens <= self.tpm:
                    event = [now, float(est_tokens)]
                    self.events.append(event)
                    return event
                await self.sleep(max(0.05, self.WINDOW - (now - self.events[0][0])))

    def has_capacity(self, est_tokens: int) -> bool:
        est_tokens = min(est_tokens, self.tpm)
        now = self.clock()
        self._prune(now)
        used = sum(e[1] for e in self.events)
        return len(self.events) < self.rpm and used + est_tokens <= self.tpm

    @staticmethod
    def settle(event: list[float], actual_tokens: int) -> None:
        event[1] = float(actual_tokens)


# ---------------------------------------------------------------- Groq

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


def parse_reset(value: str | None) -> float | None:
    """Groq reset headers look like "7.66s", "2m59.56s" or "1h2m3s"."""
    if not value:
        return None
    total, found = 0.0, False
    for num, unit in re.findall(r"([\d.]+)(ms|h|m|s)", value):
        found = True
        total += float(num) * {"h": 3600, "m": 60, "s": 1, "ms": 0.001}[unit]
    return total if found else None


def retry_delay(headers: httpx.Headers, attempt: int) -> float:
    """Wait after a 429: retry-after if present, else the reset headers, else backoff."""
    ra = headers.get("retry-after")
    if ra:
        try:
            return float(ra)
        except ValueError:
            pass
    # Not x-ratelimit-reset-requests: that header describes the *daily* request window and
    # is long even when only the per-minute token limit was hit.
    reset = parse_reset(headers.get("x-ratelimit-reset-tokens"))
    if reset is not None:
        return reset
    return min(60.0, 2.0 * 2**attempt)


def strip_think(text: str) -> str:
    """Some reasoning models (e.g. Qwen) may prefix replies with <think>...</think>."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


class GroqProvider(Provider):
    name = "groq"

    def __init__(
        self,
        api_key: str,
        rpm: int = 30,
        tpm: int = 8000,
        max_wait_seconds: float = 20.0,
        timeout: float = 45.0,
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        if not api_key:
            raise ProviderError("GROQ_API_KEY is not set (add it to backend/.env)")
        self._key = api_key  # never logged
        self.client = client or httpx.AsyncClient(timeout=timeout)
        self.sleep = sleep
        self.max_wait = max_wait_seconds
        self._throttles: dict[str, Throttle] = {}  # Groq's limits are per model
        self._rpm, self._tpm, self._clock = rpm, tpm, clock
        # model -> clock time until which Groq said its quota is exhausted. While blocked we
        # don't send requests at all (no wasted round trip per round, DECISIONS_LOG B12).
        self._blocked_until: dict[str, float] = {}

    def blocked_for(self, model: str) -> float:
        """Seconds until this model's exhausted quota resets (0 = not blocked)."""
        return max(0.0, self._blocked_until.get(model, 0.0) - self._clock())

    def _throttle(self, model: str) -> Throttle:
        if model not in self._throttles:
            self._throttles[model] = Throttle(self._rpm, self._tpm, self._clock, self.sleep)
        return self._throttles[model]

    def has_capacity(self, model: str, est_tokens: int) -> bool:
        return self.blocked_for(model) == 0 and self._throttle(model).has_capacity(est_tokens)

    async def complete(self, messages, model, temperature, json_schema=None, max_tokens=2000, extra=None):
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_completion_tokens": max_tokens,
            **(extra or {}),
        }
        if json_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "response", "strict": True, "schema": json_schema},
            }
        if (wait := self.blocked_for(model)) > 0:
            raise QuotaExhausted(f"Groq quota for {model}: retry in {wait:.0f}s", wait)
        est = sum(len(m["content"]) for m in messages) // 4 + max_tokens
        throttle = self._throttle(model)
        for attempt in range(4):
            event = await throttle.acquire(est)
            try:
                r = await self.client.post(
                    GROQ_URL, json=body, headers={"Authorization": f"Bearer {self._key}"}
                )
            except httpx.HTTPError as e:
                if attempt >= 2:
                    raise ProviderError(f"network error: {type(e).__name__}") from None
                await self.sleep(1.0 * 2**attempt)
                continue
            if r.status_code == 429:
                wait = retry_delay(r.headers, attempt)
                if wait > self.max_wait:
                    self._blocked_until[model] = self._clock() + wait
                    raise QuotaExhausted(f"Groq quota for {model}: retry in {wait:.0f}s", wait)
                await self.sleep(wait)
                continue
            if r.status_code >= 500:
                await self.sleep(1.0 * 2**attempt)
                continue
            if r.status_code == 400 and json_schema is not None and "json_validate_failed" in r.text:
                # Groq rejects schema-violating output with a 400. Surface it as an invalid
                # reply so the clue generator's retry-with-errors loop handles it.
                return "<<invalid json: provider rejected the output>>"
            if r.status_code >= 400:
                raise ProviderError(f"Groq HTTP {r.status_code}: {r.text[:300]}")
            data = r.json()
            usage = data.get("usage") or {}
            if usage.get("total_tokens"):
                Throttle.settle(event, int(usage["total_tokens"]))
            log.info("llm_call", extra={"model": model, "prompt_tokens": usage.get("prompt_tokens"),
                                        "completion_tokens": usage.get("completion_tokens"),
                                        "remaining_tokens_min": r.headers.get("x-ratelimit-remaining-tokens"),
                                        "remaining_requests_day": r.headers.get("x-ratelimit-remaining-requests")})
            return strip_think(data["choices"][0]["message"].get("content") or "")
        raise ProviderError(f"Groq: gave up after repeated 429/5xx for {model}")


# ---------------------------------------------------------------- scripted (tests)


class ScriptedProvider(Provider):
    """Returns canned replies in order. Items may be strings, exceptions (raised), or
    callables (messages -> str). Records every call for assertions."""

    name = "scripted"

    def __init__(self, script: list[Any], busy_models: set[str] | None = None):
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []
        self.busy_models = busy_models or set()

    def has_capacity(self, model: str, est_tokens: int) -> bool:
        return model not in self.busy_models

    async def complete(self, messages, model, temperature, json_schema=None, max_tokens=2000, extra=None):
        self.calls.append({"messages": messages, "model": model, "schema": json_schema})
        if not self.script:
            raise AssertionError("ScriptedProvider ran out of replies")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item(messages) if callable(item) else item
